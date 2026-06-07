// Raw file streaming with HTTP Range support (browser <video> needs 206).
package api

import (
	"io"
	"mime"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

func (s *Server) filesRaw(w http.ResponseWriter, r *http.Request, id string) {
	if _, err := s.mgr.Get(id); err != nil {
		writeErr(w, err)
		return
	}
	path := r.URL.Query().Get("path")
	if path == "" {
		writeJSON(w, 400, map[string]string{"detail": "path is required"})
		return
	}
	abs, err := s.mgr.Backend().RawPath(id, path)
	if err != nil {
		writeErr(w, err)
		return
	}
	f, err := os.Open(abs)
	if err != nil {
		writeErr(w, err)
		return
	}
	defer f.Close()
	info, _ := f.Stat()
	total := info.Size()
	ctype := mime.TypeByExtension(filepath.Ext(abs))
	if ctype == "" {
		ctype = "application/octet-stream"
	}
	w.Header().Set("Content-Type", ctype)
	w.Header().Set("Accept-Ranges", "bytes")

	rangeHdr := r.Header.Get("Range")
	if rangeHdr != "" && strings.HasPrefix(rangeHdr, "bytes=") {
		spec := strings.TrimPrefix(rangeHdr, "bytes=")
		dash := strings.IndexByte(spec, '-')
		if dash >= 0 {
			start, _ := strconv.ParseInt(spec[:dash], 10, 64)
			var end int64 = total - 1
			if spec[dash+1:] != "" {
				if e, perr := strconv.ParseInt(spec[dash+1:], 10, 64); perr == nil {
					end = e
				}
			}
			if start < 0 {
				start = 0
			}
			if end >= total {
				end = total - 1
			}
			length := end - start + 1
			w.Header().Set("Content-Range", "bytes "+strconv.FormatInt(start, 10)+"-"+strconv.FormatInt(end, 10)+"/"+strconv.FormatInt(total, 10))
			w.Header().Set("Content-Length", strconv.FormatInt(length, 10))
			w.WriteHeader(http.StatusPartialContent)
			_, _ = f.Seek(start, io.SeekStart)
			_, _ = io.CopyN(w, f, length)
			return
		}
	}
	w.Header().Set("Content-Length", strconv.FormatInt(total, 10))
	w.WriteHeader(http.StatusOK)
	_, _ = io.Copy(w, f)
}
