// Fake OpenAI-compatible streaming endpoint. Ground truth for what the
// framework under test pulled from "the model".
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net/http"
	"sync"
	"sync/atomic"
	"time"
)

type rec struct {
	Rid      string `json:"rid"`
	Start    int64  `json:"start_ns"`
	End      int64  `json:"end_ns"`
	Chunks   int    `json:"chunks"`
	Canceled bool   `json:"canceled"`
}

var (
	mu     sync.Mutex
	recs   []rec
	open   atomic.Int64
	tokens = flag.Int("tokens", 300, "chunks per answer")
	every  = flag.Duration("every", 20*time.Millisecond, "interval between chunks (also first-token delay)")
)

const chunk = `{"id":"chatcmpl-fake","object":"chat.completion.chunk","model":"fake","choices":[{"index":0,"delta":{"content":"tok "}}]}`

func stream(w http.ResponseWriter, r *http.Request) {
	rc := rec{Rid: r.Header.Get("x-request-id"), Start: time.Now().UnixNano()}
	open.Add(1)
	defer func() {
		open.Add(-1)
		rc.End = time.Now().UnixNano()
		mu.Lock()
		recs = append(recs, rc)
		mu.Unlock()
	}()
	fl := w.(http.Flusher)
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.WriteHeader(200)
	fl.Flush()
	t := time.NewTicker(*every)
	defer t.Stop()
	ctx := r.Context()
	for i := 0; i < *tokens; i++ {
		select {
		case <-ctx.Done():
			rc.Canceled = true
			return
		case <-t.C:
		}
		if _, err := fmt.Fprintf(w, "data: %s\n\n", chunk); err != nil {
			rc.Canceled = true
			return
		}
		fl.Flush()
		rc.Chunks++
	}
	fmt.Fprint(w, "data: [DONE]\n\n")
	fl.Flush()
}

func stats(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	defer mu.Unlock()
	out := map[string]any{"finished": len(recs), "open": open.Load()}
	if r.URL.Query().Get("full") == "1" {
		out["records"] = recs
	}
	json.NewEncoder(w).Encode(out)
}

func reset(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	recs = nil
	mu.Unlock()
	w.Write([]byte("ok"))
}

func main() {
	addr := flag.String("addr", ":9000", "listen address")
	flag.Parse()
	http.HandleFunc("POST /v1/chat/completions", stream)
	http.HandleFunc("GET /stats", stats)
	http.HandleFunc("POST /reset", reset)
	log.Fatal(http.ListenAndServe(*addr, nil))
}
