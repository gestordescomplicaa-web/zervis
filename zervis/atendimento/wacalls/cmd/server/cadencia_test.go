package main

import (
	"context"
	"testing"
	"time"
)

func TestCadenciadorRespeitaIntervaloEJanela(t *testing.T) {
	c := &cadenciadorEnvio{
		minIntervalo: 25 * time.Millisecond,
		maxIntervalo: 35 * time.Millisecond,
		maxPorMinuto: 3,
		digitando:    10 * time.Millisecond,
	}
	inicio := time.Now()
	for range 3 {
		if err := c.aguardar(context.Background(), time.Now); err != nil {
			t.Fatalf("aguardar falhou: %v", err)
		}
	}
	decorrido := time.Since(inicio)
	if decorrido < 45*time.Millisecond {
		t.Fatalf("esperava pacing minimo de ~50ms para 3 envios, levou %v", decorrido)
	}
	// 4º envio dentro da janela de 1 minuto respeita cancelamento do contexto.
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Millisecond)
	defer cancel()
	if err := c.aguardar(ctx, time.Now); err == nil {
		t.Fatalf("esperava bloqueio/timeout pelo teto de 3/min")
	}
}

func TestCitacoesRecentesIsolaChatEMontaReply(t *testing.T) {
	cit := novasCitacoes()
	agora := time.Now()
	chatA := "120363000001@g.us"
	chatB := "120363000002@g.us"
	cit.guardar("s1:M1", "M1", "5511999990001@s.whatsapp.net", chatA, "qual o valor do plano?", agora)

	if _, ok := cit.pegar("s1:M1", chatB, agora); ok {
		t.Fatalf("nao deveria devolver citacao de outro chat")
	}
	achada, ok := cit.pegar("s1:M1", chatA, agora.Add(10*time.Minute))
	if !ok || achada.stanzaID != "M1" {
		t.Fatalf("esperava citacao valida, veio ok=%v achada=%+v", ok, achada)
	}
	msg := montarMensagemWhatsApp("O plano custa R$ 99.", achada)
	if msg.GetExtendedTextMessage().GetContextInfo().GetStanzaID() != "M1" {
		t.Fatalf("StanzaID nao preenchido no reply citado")
	}
	if msg.GetExtendedTextMessage().GetContextInfo().GetParticipant() != "5511999990001@s.whatsapp.net" {
		t.Fatalf("Participant nao preenchido no reply citado")
	}
	simples := montarMensagemWhatsApp("Oi", nil)
	if simples.GetConversation() != "Oi" {
		t.Fatalf("mensagem sem citacao deveria usar Conversation")
	}
}
