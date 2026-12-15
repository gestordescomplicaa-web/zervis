package main

// HIGIENE ANTI-BAN E RESPOSTA CITADA PARA MULTIPLOS GRUPOS.
//
// Quando um mesmo número atende 10+ grupos simultâneos, disparar SendMessage
// colado em milissegundos é o principal gatilho de bloqueio temporário.
// Este arquivo garante, por sessão:
//   1. Espaçamento mínimo com jitter aleatório entre envios (padrão 1,2–2,4 s).
//   2. Teto suave por minuto em janela deslizante (padrão 20 envios/min).
//   3. Presença breve "digitando..." antes do envio.
//   4. Cache em memória de mensagens recentes para responder citando (reply) o
//      operador certo dentro de grupos movimentados.

import (
	"context"
	"crypto/rand"
	"math/big"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"go.mau.fi/whatsmeow/proto/waE2E"
	"google.golang.org/protobuf/proto"
)

const (
	envioMinMsPadrao     = 1200
	envioMaxMsPadrao     = 2400
	maxPorMinutoPadrao   = 20
	digitandoMsPadrao    = 600
	citacoesMaxItens     = 256
	citacoesValidade     = 2 * time.Hour
	citacaoResumoMaxRune = 180
)

type cadenciadorEnvio struct {
	mu           sync.Mutex
	minIntervalo time.Duration
	maxIntervalo time.Duration
	maxPorMinuto int
	digitando    time.Duration
	ultimoEnvio  time.Time
	janela       []time.Time
}

func envInteiro(nome string, padrao int) int {
	bruto := strings.TrimSpace(os.Getenv(nome))
	if bruto == "" {
		return padrao
	}
	v, err := strconv.Atoi(bruto)
	if err != nil || v < 0 {
		return padrao
	}
	return v
}

func novoCadenciadorEnvio() *cadenciadorEnvio {
	minMs := envInteiro("WACALLS_ENVIO_MIN_MS", envioMinMsPadrao)
	maxMs := envInteiro("WACALLS_ENVIO_MAX_MS", envioMaxMsPadrao)
	if maxMs < minMs {
		maxMs = minMs
	}
	maxMin := envInteiro("WACALLS_MAX_POR_MINUTO", maxPorMinutoPadrao)
	digMs := envInteiro("WACALLS_DIGITANDO_MS", digitandoMsPadrao)
	return &cadenciadorEnvio{
		minIntervalo: time.Duration(minMs) * time.Millisecond,
		maxIntervalo: time.Duration(maxMs) * time.Millisecond,
		maxPorMinuto: maxMin,
		digitando:    time.Duration(digMs) * time.Millisecond,
	}
}

func jitterEntre(minD, maxD time.Duration) time.Duration {
	if maxD <= minD {
		return minD
	}
	span := int64(maxD - minD)
	n, err := rand.Int(rand.Reader, big.NewInt(span+1))
	if err != nil {
		return minD + (maxD-minD)/2
	}
	return minD + time.Duration(n.Int64())
}

func esperarComContexto(ctx context.Context, d time.Duration) error {
	if d <= 0 {
		return nil
	}
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

func (c *cadenciadorEnvio) duracaoDigitando() time.Duration {
	if c == nil || c.digitando <= 0 {
		return 0
	}
	minD := (c.digitando * 6) / 10
	maxD := (c.digitando * 12) / 10
	return jitterEntre(minD, maxD)
}

// aguardar aplica espaçamento com jitter e teto por minuto sem derrubar a requisição.
func (c *cadenciadorEnvio) aguardar(ctx context.Context, agora func() time.Time) error {
	if c == nil {
		return nil
	}
	if agora == nil {
		agora = time.Now
	}
	for {
		c.mu.Lock()
		now := agora()
		corte := now.Add(-time.Minute)
		ativos := c.janela[:0]
		for _, ts := range c.janela {
			if ts.After(corte) {
				ativos = append(ativos, ts)
			}
		}
		c.janela = ativos

		var espera time.Duration
		if c.maxPorMinuto > 0 && len(c.janela) >= c.maxPorMinuto {
			espera = c.janela[0].Add(time.Minute).Sub(now)
		}
		if !c.ultimoEnvio.IsZero() && c.minIntervalo > 0 {
			alvo := c.ultimoEnvio.Add(jitterEntre(c.minIntervalo, c.maxIntervalo))
			if d := alvo.Sub(now); d > espera {
				espera = d
			}
		}
		if espera <= 0 {
			c.ultimoEnvio = now
			c.janela = append(c.janela, now)
			c.mu.Unlock()
			return nil
		}
		c.mu.Unlock()
		if err := esperarComContexto(ctx, espera); err != nil {
			return err
		}
	}
}

type citacaoMsg struct {
	stanzaID    string
	participant string
	chatJID     string
	texto       string
	em          time.Time
}

type citacoesRecentes struct {
	mu    sync.Mutex
	itens map[string]citacaoMsg
	ordem []string
}

func novasCitacoes() *citacoesRecentes {
	return &citacoesRecentes{itens: map[string]citacaoMsg{}}
}

func (c *citacoesRecentes) guardar(eventID, stanzaID, participant, chatJID, texto string, agora time.Time) {
	if c == nil || eventID == "" || stanzaID == "" || chatJID == "" {
		return
	}
	runas := []rune(strings.TrimSpace(texto))
	if len(runas) > citacaoResumoMaxRune {
		texto = string(runas[:citacaoResumoMaxRune]) + "…"
	} else {
		texto = string(runas)
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if _, existe := c.itens[eventID]; !existe {
		c.ordem = append(c.ordem, eventID)
	}
	c.itens[eventID] = citacaoMsg{
		stanzaID:    stanzaID,
		participant: participant,
		chatJID:     chatJID,
		texto:       texto,
		em:          agora,
	}
	for len(c.ordem) > citacoesMaxItens {
		antigo := c.ordem[0]
		c.ordem = c.ordem[1:]
		delete(c.itens, antigo)
	}
}

func (c *citacoesRecentes) pegar(eventID, chatJID string, agora time.Time) (*citacaoMsg, bool) {
	if c == nil || eventID == "" || chatJID == "" {
		return nil, false
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	it, ok := c.itens[eventID]
	if !ok {
		return nil, false
	}
	if agora.Sub(it.em) > citacoesValidade || it.chatJID != chatJID {
		return nil, false
	}
	copia := it
	return &copia, true
}

func montarMensagemWhatsApp(texto string, cit *citacaoMsg) *waE2E.Message {
	if cit == nil || cit.stanzaID == "" {
		return &waE2E.Message{Conversation: proto.String(texto)}
	}
	ctxInfo := &waE2E.ContextInfo{
		StanzaID:      proto.String(cit.stanzaID),
		QuotedMessage: &waE2E.Message{Conversation: proto.String(cit.texto)},
	}
	if cit.participant != "" {
		ctxInfo.Participant = proto.String(cit.participant)
	}
	return &waE2E.Message{
		ExtendedTextMessage: &waE2E.ExtendedTextMessage{
			Text:        proto.String(texto),
			ContextInfo: ctxInfo,
		},
	}
}
