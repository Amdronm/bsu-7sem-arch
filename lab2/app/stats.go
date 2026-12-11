package main

import (
	"bufio"
	"context"
	"fmt"
	"log"
	"os"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Stats собирает посекундные метрики на стороне сервера и пишет их в CSV.
// Нужен для временных графиков (особенно в сценариях отказа Redis),
// т.к. k6 выдаёт только агрегированную сводку.
type Stats struct {
	db *pgxpool.Pool

	requests    atomic.Int64
	errors5xx   atomic.Int64
	cacheHits   atomic.Int64
	cacheMisses atomic.Int64
	redisErrors atomic.Int64
	dbQueries   atomic.Int64
	dbErrors    atomic.Int64

	mu        sync.Mutex
	latencies []time.Duration
}

func NewStats(db *pgxpool.Pool) *Stats {
	return &Stats{db: db, latencies: make([]time.Duration, 0, 65536)}
}

func (s *Stats) ObserveRequest(d time.Duration, status int) {
	s.requests.Add(1)
	if status >= 500 {
		s.errors5xx.Add(1)
	}
	s.mu.Lock()
	s.latencies = append(s.latencies, d)
	s.mu.Unlock()
}

func (s *Stats) Run(ctx context.Context, path string) {
	f, err := os.Create(path)
	if err != nil {
		log.Printf("stats: %v", err)
		return
	}
	defer f.Close()
	w := bufio.NewWriter(f)
	defer w.Flush()

	fmt.Fprintln(w, "ts,rps,errors_5xx,cache_hits,cache_misses,redis_errors,db_queries,db_errors,"+
		"p50_ms,p95_ms,p99_ms,max_ms,pg_acquired,pg_waits")

	var prevWaits int64
	buf := make([]time.Duration, 0, 65536)
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case now := <-ticker.C:
			s.mu.Lock()
			buf, s.latencies = s.latencies, buf[:0]
			s.mu.Unlock()

			slices.Sort(buf)
			ps := s.db.Stat()
			waits := ps.EmptyAcquireCount()
			fmt.Fprintf(w, "%.3f,%d,%d,%d,%d,%d,%d,%d,%.3f,%.3f,%.3f,%.3f,%d,%d\n",
				float64(now.UnixMilli())/1000,
				s.requests.Swap(0), s.errors5xx.Swap(0),
				s.cacheHits.Swap(0), s.cacheMisses.Swap(0), s.redisErrors.Swap(0),
				s.dbQueries.Swap(0), s.dbErrors.Swap(0),
				pct(buf, 0.50), pct(buf, 0.95), pct(buf, 0.99), pct(buf, 1.0),
				ps.AcquiredConns(), waits-prevWaits,
			)
			prevWaits = waits
			w.Flush()
		}
	}
}

func pct(sorted []time.Duration, p float64) float64 {
	if len(sorted) == 0 {
		return 0
	}
	i := int(float64(len(sorted)-1) * p)
	return float64(sorted[i]) / float64(time.Millisecond)
}
