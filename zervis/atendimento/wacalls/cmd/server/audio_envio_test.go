package main

import (
	"encoding/base64"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"go.mau.fi/whatsmeow"
)

func oggFakeB64() string {
	dados := append([]byte("OggS"), make([]byte, 32)...)
	return base64.StdEncoding.EncodeToString(dados)
}

func TestValidarEnviarAudioRequestPrivadoEGrupoLigado(t *testing.T) {
	dir := t.TempDir()
	gruposArq := filepath.Join(dir, "whatsapp-grupos.json")
	raw, _ := json.Marshal(map[string]any{"grupos": []string{"120363000000011@g.us"}})
	if err := os.WriteFile(gruposArq, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("WACALLS_GRUPOS", gruposArq)

	// Conversa privada + forma de onda com clamp.
	val, err := validarEnviarAudioRequest(enviarAudioRequest{
		Kind:           atendimentoMessageKind,
		ChatJID:        "5511999990000@s.whatsapp.net",
		AudioB64:       oggFakeB64(),
		Seconds:        12,
		Waveform:       []int{-5, 50, 150},
		IdempotencyKey: "zervis:audio:1234",
	})
	if err != nil {
		t.Fatalf("privado recusado: %v", err)
	}
	if len(val.waveform) != 3 || val.waveform[0] != 0 || val.waveform[1] != 50 || val.waveform[2] != 100 {
		t.Fatalf("waveform inesperado: %v", val.waveform)
	}

	// Grupo ligado aceito.
	if _, err := validarEnviarAudioRequest(enviarAudioRequest{
		Kind:           atendimentoMessageKind,
		ChatJID:        "120363000000011@g.us",
		AudioB64:       oggFakeB64(),
		Seconds:        8,
		IdempotencyKey: "grupo:audio:1234",
	}); err != nil {
		t.Fatalf("grupo ligado recusado: %v", err)
	}

	// Grupo NÃO ligado recusado.
	if _, err := validarEnviarAudioRequest(enviarAudioRequest{
		Kind:           atendimentoMessageKind,
		ChatJID:        "120363999999999@g.us",
		AudioB64:       oggFakeB64(),
		Seconds:        8,
		IdempotencyKey: "grupo:audio:9999",
	}); err == nil {
		t.Fatal("grupo não ligado foi aceito")
	}
}

func TestValidarEnviarAudioRejeitaInvalidos(t *testing.T) {
	naoOgg := base64.StdEncoding.EncodeToString([]byte("RIFF0000WAVEfmt_not_ogg_bytes"))
	for _, caso := range []enviarAudioRequest{
		{Kind: agendaMessageKind, ChatJID: "5511999990000@s.whatsapp.net", AudioB64: oggFakeB64(), Seconds: 5, IdempotencyKey: "aud:12345678"},
		{Kind: atendimentoMessageKind, ChatJID: "5511999990000@s.whatsapp.net", AudioB64: naoOgg, Seconds: 5, IdempotencyKey: "aud:12345678"},
		{Kind: atendimentoMessageKind, ChatJID: "5511999990000@s.whatsapp.net", AudioB64: "!!!invalido!!!", Seconds: 5, IdempotencyKey: "aud:12345678"},
		{Kind: atendimentoMessageKind, ChatJID: "5511999990000@s.whatsapp.net", AudioB64: oggFakeB64(), Seconds: 0, IdempotencyKey: "aud:12345678"},
		{Kind: atendimentoMessageKind, ChatJID: "5511999990000@s.whatsapp.net", AudioB64: oggFakeB64(), Seconds: 301, IdempotencyKey: "aud:12345678"},
		{Kind: atendimentoMessageKind, ChatJID: "5511999990000@s.whatsapp.net", AudioB64: oggFakeB64(), Seconds: 5, IdempotencyKey: "curto"},
	} {
		if _, err := validarEnviarAudioRequest(caso); err == nil {
			t.Fatalf("caso inválido aceito: %+v", caso)
		}
	}
}

func TestMontarMensagemAudioWhatsAppPTT(t *testing.T) {
	up := whatsmeow.UploadResponse{
		URL:           "https://mmg.whatsapp.net/o1/v/t62.7117-24/abc",
		DirectPath:    "/o1/v/t62.7117-24/abc",
		MediaKey:      []byte{1, 2, 3},
		FileEncSHA256: []byte{4, 5, 6},
		FileSHA256:    []byte{7, 8, 9},
		FileLength:    2048,
	}
	cit := &citacaoMsg{
		stanzaID:    "3EB0ORIG",
		participant: "5511999990000@s.whatsapp.net",
		texto:       "Manda em áudio",
	}
	msg := montarMensagemAudioWhatsApp(up, 9, []byte{10, 40, 80}, cit)
	am := msg.GetAudioMessage()
	if am == nil {
		t.Fatal("AudioMessage ausente")
	}
	if !am.GetPTT() {
		t.Fatal("esperado PTT=true")
	}
	if am.GetMimetype() != audioEnvioMime {
		t.Fatalf("mimetype inesperado: %q", am.GetMimetype())
	}
	if am.GetSeconds() != 9 || am.GetFileLength() != 2048 {
		t.Fatalf("metadados inesperados: sec=%d len=%d", am.GetSeconds(), am.GetFileLength())
	}
	if am.GetContextInfo().GetStanzaID() != "3EB0ORIG" {
		t.Fatalf("citação perdida: %+v", am.GetContextInfo())
	}
}
