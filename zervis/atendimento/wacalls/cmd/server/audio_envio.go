package main

// ENVIO DE NOTA DE VOZ (PTT OGG/Opus) — Zérvis (Harness Corporativo 2.0).
//
// Segue exatamente as mesmas travas de `agendamessage.go`: categoria fechada (`atendimento_reply`),
// destino validado por `destinoPermitido` (conversa privada ou grupo ligado em `WACALLS_GRUPOS`),
// idempotência durável em `agenda_message_receipts`, cadência anti-ban e presença de gravação
// (`ChatPresenceMediaAudio`).

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"sort"
	"strings"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/proto"
)

const (
	audioEnvioMaxHTTPBytes = 4 << 20 // JSON + base64 de até 2 MB
	audioEnvioMaxOGGBytes  = 2 << 20
	audioEnvioMaxSegundos  = 300
	audioEnvioMaxWaveform  = 64
	audioEnvioTimeout      = 60 * time.Second
	audioEnvioMime         = "audio/ogg; codecs=opus"
)

var oggMagic = []byte("OggS")

type enviarAudioRequest struct {
	Kind           string   `json:"kind"`
	Phones         []string `json:"phones,omitempty"`
	ChatJID        string   `json:"chat_jid,omitempty"`
	AudioB64       string   `json:"audio_b64"`
	Seconds        uint32   `json:"seconds"`
	Waveform       []int    `json:"waveform,omitempty"`
	IdempotencyKey string   `json:"idempotency_key"`
	ReplyTo        string   `json:"reply_to,omitempty"`
}

type enviarAudioValidado struct {
	req      enviarAudioRequest
	oggBytes []byte
	waveform []byte
}

func validarEnviarAudioRequest(body enviarAudioRequest) (enviarAudioValidado, error) {
	body.Kind = strings.TrimSpace(body.Kind)
	body.IdempotencyKey = strings.TrimSpace(body.IdempotencyKey)
	body.ReplyTo = strings.TrimSpace(body.ReplyTo)
	body.ChatJID = strings.TrimSpace(body.ChatJID)
	body.AudioB64 = strings.TrimSpace(body.AudioB64)

	if body.Kind != atendimentoMessageKind {
		return enviarAudioValidado{}, errors.New("unsupported message kind")
	}
	if len(body.ReplyTo) > 160 {
		return enviarAudioValidado{}, errors.New("invalid reply_to")
	}
	if !agendaIdempotencyPattern.MatchString(body.IdempotencyKey) {
		return enviarAudioValidado{}, errors.New("invalid idempotency_key")
	}
	if body.Seconds == 0 || body.Seconds > audioEnvioMaxSegundos {
		return enviarAudioValidado{}, fmt.Errorf("seconds must be between 1 and %d", audioEnvioMaxSegundos)
	}
	if body.AudioB64 == "" {
		return enviarAudioValidado{}, errors.New("audio_b64 required")
	}
	ogg, err := base64.StdEncoding.DecodeString(body.AudioB64)
	if err != nil {
		return enviarAudioValidado{}, errors.New("invalid audio_b64")
	}
	if len(ogg) < 16 || len(ogg) > audioEnvioMaxOGGBytes || !bytes.HasPrefix(ogg, oggMagic) {
		return enviarAudioValidado{}, errors.New("invalid OGG/Opus audio")
	}
	var wf []byte
	if len(body.Waveform) > 0 {
		limite := len(body.Waveform)
		if limite > audioEnvioMaxWaveform {
			limite = audioEnvioMaxWaveform
		}
		wf = make([]byte, limite)
		for i := 0; i < limite; i++ {
			v := body.Waveform[i]
			if v < 0 {
				v = 0
			} else if v > 100 {
				v = 100
			}
			wf[i] = byte(v)
		}
	}

	if body.ChatJID != "" {
		if len(body.Phones) > 0 {
			return enviarAudioValidado{}, errors.New("chat_jid or phones, not both")
		}
		if _, err := destinoPermitido(body.ChatJID); err != nil {
			return enviarAudioValidado{}, err
		}
		return enviarAudioValidado{req: body, oggBytes: ogg, waveform: wf}, nil
	}
	if len(body.Phones) == 0 || len(body.Phones) > agendaMessageMaxPhones {
		return enviarAudioValidado{}, fmt.Errorf("phones must contain 1 to %d candidates", agendaMessageMaxPhones)
	}
	phones := make([]string, 0, len(body.Phones))
	seen := make(map[string]struct{}, len(body.Phones))
	for _, raw := range body.Phones {
		phone := normalizePhone(raw)
		if len(phone) < 8 || len(phone) > 20 {
			return enviarAudioValidado{}, errors.New("invalid phone candidate")
		}
		if _, ok := seen[phone]; ok {
			continue
		}
		seen[phone] = struct{}{}
		phones = append(phones, phone)
	}
	if len(phones) == 0 {
		return enviarAudioValidado{}, errors.New("phones required")
	}
	body.Phones = phones
	return enviarAudioValidado{req: body, oggBytes: ogg, waveform: wf}, nil
}

func audioPayloadHash(v enviarAudioValidado) string {
	phones := append([]string(nil), v.req.Phones...)
	sort.Strings(phones)
	alvo := strings.Join(phones, ",")
	if v.req.ChatJID != "" {
		alvo = "chat:" + v.req.ChatJID
	}
	audioSum := sha256.Sum256(v.oggBytes)
	sum := sha256.Sum256([]byte("audio:" + alvo + "\x00" + hex.EncodeToString(audioSum[:])))
	return hex.EncodeToString(sum[:])
}

func montarMensagemAudioWhatsApp(
	up whatsmeow.UploadResponse,
	segundos uint32,
	waveform []byte,
	cit *citacaoMsg,
) *waE2E.Message {
	audioMsg := &waE2E.AudioMessage{
		URL:           proto.String(up.URL),
		DirectPath:    proto.String(up.DirectPath),
		MediaKey:      up.MediaKey,
		Mimetype:      proto.String(audioEnvioMime),
		FileEncSHA256: up.FileEncSHA256,
		FileSHA256:    up.FileSHA256,
		FileLength:    proto.Uint64(up.FileLength),
		Seconds:       proto.Uint32(segundos),
		PTT:           proto.Bool(true),
	}
	if len(waveform) > 0 {
		audioMsg.Waveform = waveform
	}
	if cit != nil && cit.stanzaID != "" {
		ctxInfo := &waE2E.ContextInfo{
			StanzaID:      proto.String(cit.stanzaID),
			QuotedMessage: &waE2E.Message{Conversation: proto.String(cit.texto)},
		}
		if cit.participant != "" {
			ctxInfo.Participant = proto.String(cit.participant)
		}
		audioMsg.ContextInfo = ctxInfo
	}
	return &waE2E.Message{AudioMessage: audioMsg}
}

func (s *server) handleEnviarAudio(w http.ResponseWriter, r *http.Request) {
	sess := s.sessionByID(w, r.PathValue("sid"))
	if sess == nil {
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, audioEnvioMaxHTTPBytes)
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	var raw enviarAudioRequest
	if err := decoder.Decode(&raw); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON body"})
		return
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "single JSON object required"})
		return
	}
	validado, err := validarEnviarAudioRequest(raw)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	body := validado.req

	sess.agendaMessageMu.Lock()
	defer sess.agendaMessageMu.Unlock()

	payloadHash := audioPayloadHash(validado)
	receipt, err := lerReciboAgenda(r.Context(), s.db, sess.id, body.IdempotencyKey)
	if err != nil {
		s.log.Error("audio receipt lookup failed", "session", sess.id, "error", err)
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "receipt lookup failed"})
		return
	}
	if receipt != nil {
		if receipt.PayloadHash != payloadHash {
			writeJSON(w, http.StatusConflict, map[string]string{"error": "idempotency key reused with different payload"})
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{
			"acknowledged": true,
			"duplicate":    true,
			"message_id":   receipt.MessageID,
			"phone":        receipt.Target,
		})
		return
	}

	if sess.client == nil || sess.client.Store.ID == nil ||
		!sess.client.IsConnected() || !sess.client.IsLoggedIn() {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "session not connected"})
		return
	}

	var target types.JID
	phone := ""
	if body.ChatJID != "" {
		target, _ = destinoPermitido(body.ChatJID)
		phone = target.String()
	} else {
		lookupCtx, lookupCancel := context.WithTimeout(r.Context(), 10*time.Second)
		registered, err := sess.resolvePhoneCandidates(lookupCtx, body.Phones)
		lookupCancel()
		if err != nil {
			s.log.Warn("audio recipient lookup failed", "session", sess.id, "error", err)
			writeJSON(w, http.StatusBadGateway, map[string]string{"error": "recipient lookup failed"})
			return
		}
		if len(registered) == 0 {
			writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "recipient is not registered on WhatsApp"})
			return
		}
		if len(registered) > 1 {
			writeJSON(w, http.StatusConflict, map[string]string{"error": "ambiguous WhatsApp recipient"})
			return
		}
		phone = registered[0]
		target = types.NewJID(phone, types.DefaultUserServer)
	}

	if err := sess.cadencia.aguardar(r.Context(), time.Now); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "send pacing cancelled"})
		return
	}
	sendCtx, sendCancel := context.WithTimeout(r.Context(), audioEnvioTimeout)
	if dig := sess.cadencia.duracaoDigitando(); dig > 0 {
		_ = sess.client.SendChatPresence(sendCtx, target, types.ChatPresenceComposing, types.ChatPresenceMediaAudio)
		_ = esperarComContexto(sendCtx, dig)
	}
	uploaded, err := sess.client.Upload(sendCtx, validado.oggBytes, whatsmeow.MediaAudio)
	if err != nil {
		if sess.cadencia != nil && sess.cadencia.digitando > 0 {
			_ = sess.client.SendChatPresence(sendCtx, target, types.ChatPresencePaused, types.ChatPresenceMediaAudio)
		}
		sendCancel()
		s.log.Warn("audio upload failed", "session", sess.id, "error", err)
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "audio upload failed"})
		return
	}
	var cit *citacaoMsg
	if body.ReplyTo != "" && sess.mgr != nil && sess.mgr.citacoes != nil {
		cit, _ = sess.mgr.citacoes.pegar(body.ReplyTo, target.String(), time.Now())
	}
	messageID := agendaDeterministicMessageID(sess.id, body.IdempotencyKey)
	response, err := sess.client.SendMessage(
		sendCtx,
		target,
		montarMensagemAudioWhatsApp(uploaded, body.Seconds, validado.waveform, cit),
		whatsmeow.SendRequestExtra{ID: messageID, Timeout: 20 * time.Second},
	)
	if sess.cadencia != nil && sess.cadencia.digitando > 0 {
		_ = sess.client.SendChatPresence(sendCtx, target, types.ChatPresencePaused, types.ChatPresenceMediaAudio)
	}
	sendCancel()
	if err != nil {
		s.log.Warn("audio message not acknowledged", "session", sess.id,
			"message_id", messageID, "error", err)
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "message was not acknowledged"})
		return
	}
	if response.ID != "" {
		messageID = response.ID
	}
	if err := gravarReciboAgenda(r.Context(), s.db, sess.id, body.IdempotencyKey,
		messageID, phone, payloadHash); err != nil {
		s.log.Error("audio message acknowledged without local receipt", "session", sess.id,
			"message_id", messageID, "error", err)
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "message acknowledged but receipt failed"})
		return
	}
	s.log.Info("audio message acknowledged", "session", sess.id, "message_id", messageID, "seconds", body.Seconds)
	writeJSON(w, http.StatusOK, map[string]any{
		"acknowledged": true,
		"duplicate":    false,
		"message_id":   messageID,
		"phone":        phone,
	})
}
