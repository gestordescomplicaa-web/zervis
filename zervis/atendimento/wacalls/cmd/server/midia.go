package main

// MÍDIA SOB PEDIDO (Zérvis): documentos (planilhas, PDFs, textos) e imagens recebidos no
// WhatsApp. Mantém a captura 100% passiva: guardamos apenas a referência da mensagem em memória
// por poucos minutos e só baixamos sob demanda quando o Zé solicita para um grupo ativo.

import (
	"context"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
)

const (
	midiaValidade     = 10 * time.Minute
	midiaGuardadasMax = 200
	midiaBytesMax     = 15 << 20 // 15 MB por documento ou imagem
)

type midiaGuardada struct {
	msg     whatsmeow.DownloadableMessage
	nome    string
	mime    string
	tamanho uint64
	em      time.Time
}

type midiasRecentes struct {
	mu    sync.Mutex
	itens map[string]midiaGuardada
	ordem []string
}

func novasMidias() *midiasRecentes {
	return &midiasRecentes{itens: map[string]midiaGuardada{}}
}

func (m *midiasRecentes) guardar(
	id string,
	msg whatsmeow.DownloadableMessage,
	nome string,
	mime string,
	tamanho uint64,
	agora time.Time,
) {
	if msg == nil || id == "" {
		return
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ja := m.itens[id]; !ja {
		m.ordem = append(m.ordem, id)
	}
	m.itens[id] = midiaGuardada{
		msg:     msg,
		nome:    strings.TrimSpace(nome),
		mime:    strings.TrimSpace(mime),
		tamanho: tamanho,
		em:      agora,
	}
	for len(m.ordem) > midiaGuardadasMax {
		delete(m.itens, m.ordem[0])
		m.ordem = m.ordem[1:]
	}
}

// pegar devolve a referência ainda válida; um download consome a entrada.
func (m *midiasRecentes) pegar(id string, agora time.Time) (midiaGuardada, bool) {
	m.mu.Lock()
	defer m.mu.Unlock()
	g, ok := m.itens[id]
	if !ok {
		return midiaGuardada{}, false
	}
	delete(m.itens, id)
	if agora.Sub(g.em) > midiaValidade {
		return midiaGuardada{}, false
	}
	return g, true
}

// documentoDaMensagem extrai DocumentMessage direto ou encapsulado em DocumentWithCaptionMessage.
func documentoDaMensagem(msg *waE2E.Message) *waE2E.DocumentMessage {
	if msg == nil {
		return nil
	}
	if d := msg.GetDocumentMessage(); d != nil {
		return d
	}
	if wrapped := msg.GetDocumentWithCaptionMessage(); wrapped != nil {
		return wrapped.GetMessage().GetDocumentMessage()
	}
	return nil
}

// handleMidia baixa sob demanda um documento ou imagem recente pelo id do evento.
func (s *server) handleMidia(w http.ResponseWriter, r *http.Request) {
	sess := s.sessionByID(w, r.PathValue("sid"))
	if sess == nil {
		return
	}
	if s.sessions == nil || s.sessions.midias == nil {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "media not available"})
		return
	}
	g, ok := s.sessions.midias.pegar(r.URL.Query().Get("evento"), time.Now())
	if !ok {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "media not available"})
		return
	}
	if g.tamanho > midiaBytesMax {
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "media too large"})
		return
	}
	if sess.client == nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "session not connected"})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 45*time.Second)
	defer cancel()
	dados, err := sess.client.Download(ctx, g.msg)
	if err != nil {
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "download failed"})
		return
	}
	if len(dados) > midiaBytesMax {
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "media too large"})
		return
	}
	tipo := g.mime
	if tipo == "" {
		tipo = "application/octet-stream"
	}
	w.Header().Set("Content-Type", tipo)
	if g.nome != "" {
		w.Header().Set("X-File-Name", url.PathEscape(g.nome))
	}
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(dados)
}
