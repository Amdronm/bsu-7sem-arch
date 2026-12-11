package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"
)

type User struct {
	ID        int64     `json:"id"`
	Username  string    `json:"username"`
	Email     string    `json:"email"`
	FullName  string    `json:"full_name"`
	Age       int       `json:"age"`
	City      string    `json:"city"`
	Balance   float64   `json:"balance"`
	IsActive  bool      `json:"is_active"`
	Bio       string    `json:"bio"`
	CreatedAt time.Time `json:"created_at"`
}

const selectUser = `SELECT id, username, email, full_name, age, city, balance::float8, is_active, bio, created_at
FROM users WHERE id = $1`

type server struct {
	db         *pgxpool.Pool
	rdb        *redis.Client // nil, если кэш выключен
	ttl        time.Duration
	reqTimeout time.Duration
	stats      *Stats
}

func main() {
	var (
		addr       = flag.String("addr", "127.0.0.1:8080", "HTTP listen address")
		pgDSN      = flag.String("pg", "postgres://lab:lab@127.0.0.1:15432/lab?sslmode=disable", "Postgres DSN")
		redisAddr  = flag.String("redis", "127.0.0.1:16379", "Redis address")
		useCache   = flag.Bool("cache", false, "enable Redis cache-aside")
		ttl        = flag.Duration("ttl", 10*time.Minute, "cache TTL")
		pgPool     = flag.Int("pg-pool", 32, "max Postgres connections in pool")
		reqTimeout = flag.Duration("req-timeout", 2*time.Second, "per-request timeout (503 on exceed)")
		statsFile  = flag.String("stats", "", "per-second stats CSV file (empty = disabled)")
		// 3 — дефолт go-redis (ретраи с экспоненциальным backoff 8..512ms); -1 — без ретраев.
		redisRetries = flag.Int("redis-retries", 3, "go-redis MaxRetries")
	)
	flag.Parse()

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	pgCfg, err := pgxpool.ParseConfig(*pgDSN)
	if err != nil {
		log.Fatalf("pg config: %v", err)
	}
	pgCfg.MaxConns = int32(*pgPool)
	pgCfg.MinConns = int32(*pgPool)
	db, err := pgxpool.NewWithConfig(ctx, pgCfg)
	if err != nil {
		log.Fatalf("pg connect: %v", err)
	}
	defer db.Close()
	if err := db.Ping(ctx); err != nil {
		log.Fatalf("pg ping: %v", err)
	}

	s := &server{db: db, ttl: *ttl, reqTimeout: *reqTimeout}

	if *useCache {
		// Таймауты заданы явно: при падении Redis запрос не должен висеть дефолтные 3-5 секунд.
		s.rdb = redis.NewClient(&redis.Options{
			Addr:         *redisAddr,
			DialTimeout:  500 * time.Millisecond,
			ReadTimeout:  300 * time.Millisecond,
			WriteTimeout: 300 * time.Millisecond,
			MaxRetries:   *redisRetries,
			PoolSize:     128,
			MinIdleConns: 32,
		})
		defer s.rdb.Close()
		if err := s.rdb.Ping(ctx).Err(); err != nil {
			log.Fatalf("redis ping: %v", err)
		}
	}

	s.stats = NewStats(db)
	if *statsFile != "" {
		go s.stats.Run(ctx, *statsFile)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /users/{id}", s.getUser)
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusOK) })

	srv := &http.Server{Addr: *addr, Handler: mux, ReadHeaderTimeout: 5 * time.Second}
	go func() {
		<-ctx.Done()
		shCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(shCtx)
	}()

	log.Printf("listening on %s (cache=%v, pg-pool=%d)", *addr, *useCache, *pgPool)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}

func (s *server) getUser(w http.ResponseWriter, r *http.Request) {
	start := time.Now()
	status := s.handleGetUser(w, r)
	s.stats.ObserveRequest(time.Since(start), status)
}

// handleGetUser реализует cache-aside:
//  1. GET из Redis -> hit: отдаём.
//  2. miss (или Redis недоступен) -> SELECT из Postgres.
//  3. кладём результат в Redis с TTL (только если Redis отвечает).
func (s *server) handleGetUser(w http.ResponseWriter, r *http.Request) int {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id <= 0 {
		return writeErr(w, http.StatusBadRequest, "bad id")
	}
	ctx, cancel := context.WithTimeout(r.Context(), s.reqTimeout)
	defer cancel()

	key := "user:" + strconv.FormatInt(id, 10)
	redisOK := false
	if s.rdb != nil {
		val, err := s.rdb.Get(ctx, key).Bytes()
		switch {
		case err == nil:
			s.stats.cacheHits.Add(1)
			return writeJSON(w, http.StatusOK, val)
		case errors.Is(err, redis.Nil):
			s.stats.cacheMisses.Add(1)
			redisOK = true
		default:
			// Redis лежит / таймаут — деградируем до прямого чтения из БД.
			s.stats.redisErrors.Add(1)
		}
	}

	var u User
	s.stats.dbQueries.Add(1)
	err = s.db.QueryRow(ctx, selectUser, id).Scan(
		&u.ID, &u.Username, &u.Email, &u.FullName, &u.Age, &u.City, &u.Balance, &u.IsActive, &u.Bio, &u.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return writeErr(w, http.StatusNotFound, "not found")
	}
	if err != nil {
		s.stats.dbErrors.Add(1)
		if errors.Is(err, context.DeadlineExceeded) {
			return writeErr(w, http.StatusServiceUnavailable, "timeout")
		}
		return writeErr(w, http.StatusInternalServerError, "db error")
	}

	body, _ := json.Marshal(u)
	if redisOK {
		if err := s.rdb.Set(ctx, key, body, s.ttl).Err(); err != nil {
			s.stats.redisErrors.Add(1)
		}
	}
	return writeJSON(w, http.StatusOK, body)
}

func writeJSON(w http.ResponseWriter, status int, body []byte) int {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write(body)
	return status
}

func writeErr(w http.ResponseWriter, status int, msg string) int {
	b, _ := json.Marshal(map[string]string{"error": msg})
	return writeJSON(w, status, b)
}
