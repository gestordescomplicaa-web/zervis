package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
)

func TestMidiasRecentesGuardarPegarEExpiracao(t *testing.T) {
	m := novasMidias()
	agora := time.Date(2026, 12, 15, 7, 0, 0, 0, time.UTC)
	doc := &waE2E.DocumentMessage{
		FileName:   proto.String("vendas.xlsx"),
		Mimetype:   proto.String("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
		FileLength: proto.Uint64(1024),
	}
	m.guardar("s:e1", doc, "vendas.xlsx", doc.GetMimetype(), 1024, agora)

	g, ok := m.pegar("s:e1", agora.Add(2*time.Minute))
	if !ok || g.nome != "vendas.xlsx" || g.tamanho != 1024 {
		t.Fatalf("esperava mídia válida, obtive ok=%v g=%+v", ok, g)
	}
	if _, ok := m.pegar("s:e1", agora.Add(2*time.Minute)); ok {
		t.Fatalf("segunda leitura deveria consumir a entrada")
	}

	m.guardar("s:exp", doc, "antigo.pdf", "application/pdf", 500, agora)
	if _, ok := m.pegar("s:exp", agora.Add(midiaValidade+time.Second)); ok {
		t.Fatalf("mídia expirada não deveria ser entregue")
	}
}

func TestHandleMidiaRecusaGrandeDemais(t *testing.T) {
	mgr := &SessionManager{sessions: map[string]*Session{"s": {id: "s"}}, midias: novasMidias()}
	doc := &waE2E.DocumentMessage{
		FileName:   proto.String("gigante.pdf"),
		Mimetype:   proto.String("application/pdf"),
		FileLength: proto.Uint64(midiaBytesMax + 1),
	}
	mgr.midias.guardar("s:grande", doc, "gigante.pdf", "application/pdf", midiaBytesMax+1, time.Now())
	srv := &server{sessions: mgr}
	req := httptest.NewRequest(http.MethodGet, "/api/sessions/s/media?evento=s:grande", nil)
	req.SetPathValue("sid", "s")
	rec := httptest.NewRecorder()
	srv.handleMidia(rec, req)
	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("esperava 413, obtive %d", rec.Code)
	}
}

func TestDocumentoComLegendaEContextoMencao(t *testing.T) {
	ze := types.NewJID("5511999990000", types.DefaultUserServer)
	evt := &events.Message{
		Message: &waE2E.Message{
			DocumentWithCaptionMessage: &waE2E.FutureProofMessage{
				Message: &waE2E.Message{
					DocumentMessage: &waE2E.DocumentMessage{
						FileName: proto.String("planilha.xlsx"),
						Caption:  proto.String("@5511999990000 analisa"),
						ContextInfo: &waE2E.ContextInfo{
							MentionedJID: []string{ze.String()},
						},
					},
				},
			},
		},
	}
	if tipoDaMidia(evt) != "document" {
		t.Fatalf("esperava tipo document, obtive %q", tipoDaMidia(evt))
	}
	if legendaDaMidia(evt) != "@5511999990000 analisa" {
		t.Fatalf("legenda inesperada: %q", legendaDaMidia(evt))
	}
	if !chamaOZe(contextoDaMensagem(evt), ze) {
		t.Fatalf("esperava chamaOZe=true em menção na legenda do documento")
	}

	evtImg := &events.Message{
		Message: &waE2E.Message{
			ImageMessage: &waE2E.ImageMessage{
				Caption: proto.String("olha essa nota"),
				ContextInfo: &waE2E.ContextInfo{
					MentionedJID: []string{ze.String()},
				},
			},
		},
	}
	if !chamaOZe(contextoDaMensagem(evtImg), ze) {
		t.Fatalf("esperava chamaOZe=true em menção na legenda da imagem")
	}
}
