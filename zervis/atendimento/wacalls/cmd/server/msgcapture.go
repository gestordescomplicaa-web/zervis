package main

// CAPTURA PASSIVA DE MENSAGENS.
//
// O objetivo é um só: o que a empresa conversa por texto no WhatsApp vira
// contexto para o agente de voz. Quem liga depois é atendido por quem já sabe
// do que se tratava.
//
// PASSIVA quer dizer que nada de novo acontece no WhatsApp. Só lemos o que a
// sessão pareada JÁ recebeu e o whatsmeow JÁ decifrou — o evento é emitido de
// qualquer forma; até aqui nós apenas o descartávamos. Nesta captura o agente
// não responde, não marca como lido, não mexe em presença, não pede histórico e
// não baixa mídia. Pedir sincronização de histórico, em particular, é dos
// caminhos mais associados a bloqueio — e está fora de propósito.
//
// SEM MÍDIA (decisão de 13/08/2026): só texto puro. Guardamos que existiu um
// áudio ou uma imagem, nunca o arquivo. Exceção (Zérvis, ADR 0103): do áudio em
// conversa privada fica a referência, em memória, para o Zé baixar o do número
// autorizado a falar com ele (audio.go).

import (
	"context"
	"encoding/json"
	"strings"
	"time"

	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
)

// Teto de tamanho do texto guardado. Uma mensagem gigante colada não pode virar
// linha de banco sem limite nem estourar o prompt do agente lá na frente.
const textoMaxChars = 4000

// A fila absorve rajadas sem deixar mensagem de texto competir com a
// sinalizacao de voz. O envio ao painel ja possui uma segunda fila duravel
// (SQLite); esta e apenas a fronteira nao bloqueante do callback do whatsmeow.
const capturaFilaMax = 1024

type mensagemParaCaptura struct {
	sessao *Session
	evento *events.Message
}

func (m *SessionManager) enfileirarCaptura(s *Session, evt *events.Message) {
	select {
	case m.msgQueue <- mensagemParaCaptura{sessao: s, evento: evt}:
	default:
		// A telefonia e' o produto principal. Sob uma rajada maior que o limite,
		// descartamos contexto acessorio de forma VISIVEL em vez de bloquear
		// offers/transports e derrubar uma ligacao.
		s.log.Warn("fila de captura cheia; mensagem descartada", "capacidade", capturaFilaMax)
	}
}

func (m *SessionManager) rodarCapturaMensagens() {
	for {
		select {
		case <-m.appCtx.Done():
			return
		case item := <-m.msgQueue:
			item.sessao.handleMessage(item.evento)
		}
	}
}

// IDs do WhatsApp sao unicos dentro da sessao, nao constituem contrato global
// entre numeros pareados. Escopar evita que duas empresas com o mesmo id de
// evento se dedupliquem uma contra a outra no SQLite ou no Postgres.
func idEventoEscopado(sessionID, eventID string) string {
	return sessionID + ":" + eventID
}

// mensagemNormalizada é o contrato com o painel. Nomes em inglês por serem
// chave de JSON entre serviços; o resto do código segue em português.
type mensagemNormalizada struct {
	EventID   string `json:"event_id"`
	SessionID string `json:"session_id"`
	Direction string `json:"direction"` // inbound | outbound
	ChatJID   string `json:"chat_jid"`
	SenderJID string `json:"sender_jid"`
	Phone     string `json:"phone"`     // forma discável, quando dá pra resolver
	LID       string `json:"lid"`       // forma oculta, quando existe
	PushName  string `json:"push_name"` // como a pessoa se identifica no WhatsApp
	// Zérvis: como o contato está salvo na agenda do celular (vazio se não está). Na mensagem
	// enviada, é o do outro lado; PushName, nela, é o seu.
	ContactName string `json:"contact_name,omitempty"`
	Type        string `json:"type"`            // text | media
	Media       string `json:"media,omitempty"` // Zérvis: audio | image | video | document | sticker | other
	FileName    string `json:"file_name,omitempty"`
	MimeType    string `json:"mime_type,omitempty"`
	// Zérvis (ADR 0056): no grupo, ChatJID é o grupo, e Phone/LID/PushName são de quem falou.
	IsGroup   bool   `json:"is_group,omitempty"`
	GroupName string `json:"group_name,omitempty"`
	// Zérvis (ADR 0108): no grupo, a mensagem menciona o Zé ou responde a uma mensagem dele.
	CallsMe    bool   `json:"calls_me,omitempty"`
	Content    string `json:"content"`
	OccurredAt string `json:"occurred_at"`
}

// textoDaMensagem extrai o texto puro. Devolve ("", false) para o que não é
// texto — mídia, reação, enquete, revogação. O tipo do que veio é registrado
// pelo chamador; o conteúdo, não.
func textoDaMensagem(evt *events.Message) (string, bool) {
	if evt.Message == nil {
		return "", false
	}
	// Conversation = texto simples. ExtendedTextMessage = texto com contexto
	// (resposta a outra mensagem, link com prévia) — o corpo continua sendo
	// texto e interessa igual.
	if t := strings.TrimSpace(evt.Message.GetConversation()); t != "" {
		return t, true
	}
	if e := evt.Message.GetExtendedTextMessage(); e != nil {
		if t := strings.TrimSpace(e.GetText()); t != "" {
			return t, true
		}
	}
	return "", false
}

// tipoDaMidia diz o que veio, sem baixar nada: o Zé fala "ela mandou um áudio".
func tipoDaMidia(evt *events.Message) string {
	m := evt.Message
	switch {
	case m == nil:
		return "other"
	case m.GetAudioMessage() != nil:
		return "audio"
	case m.GetImageMessage() != nil:
		return "image"
	case m.GetVideoMessage() != nil:
		return "video"
	case documentoDaMensagem(m) != nil:
		return "document"
	case m.GetStickerMessage() != nil:
		return "sticker"
	}
	return "other"
}

// legendaDaMidia é o texto que a pessoa escreveu junto da foto, do vídeo ou do documento.
func legendaDaMidia(evt *events.Message) string {
	m := evt.Message
	if m == nil {
		return ""
	}
	for _, legenda := range []string{
		m.GetImageMessage().GetCaption(),
		m.GetVideoMessage().GetCaption(),
		documentoDaMensagem(m).GetCaption(),
	} {
		if t := strings.TrimSpace(legenda); t != "" {
			return t
		}
	}
	return ""
}

// identidades separa as duas formas do MESMO contato. O evento já traz o par:
// `SenderAlt`/`RecipientAlt` é a forma alternativa da que veio em `Sender`.
// Aproveitar isso evita uma consulta ao mapa de LIDs — que pode falhar e cuja
// ausência já nos custou uma ligação muda de 15s no passado.
func identidades(evt *events.Message) (telefone string, lid string) {
	principal := evt.Info.Sender
	alternativa := evt.Info.SenderAlt
	// Numa mensagem que EU enviei, quem identifica o contato é o outro lado.
	if evt.Info.IsFromMe {
		principal = evt.Info.Chat
		alternativa = evt.Info.RecipientAlt
	}
	for _, j := range []types.JID{principal, alternativa} {
		if j.IsEmpty() {
			continue
		}
		switch j.Server {
		case types.DefaultUserServer:
			if telefone == "" {
				telefone = j.User
			}
		case types.HiddenUserServer:
			if lid == "" {
				lid = j.User
			}
		}
	}
	return telefone, lid
}

// deveCapturar decide se este evento vira histórico.
//
// GRUPO FICA DE FORA (decisão de 13/08/2026): a memória do agente é por
// CONTATO, e mensagem de grupo é de muita gente ao mesmo tempo. Misturar as
// duas faria o agente atribuir a uma pessoa o que outra escreveu — pior do que
// não ter o histórico.
func deveCapturar(evt *events.Message) (string, bool) {
	// Newsletter/canal é difusão, não conversa.
	if evt.Info.Chat.Server == types.NewsletterServer {
		return "", false
	}
	// Status ("recado") não é dirigido a ninguém.
	if evt.Info.Chat.Server == types.BroadcastServer {
		return "", false
	}
	// Zérvis: passa conversa privada e, para o arquivo do Zé (ADR 0056), grupo (lista do que é
	// permitido, não do que é proibido): um tipo novo de conversa fica de fora até alguém decidir.
	// O grupo é guardado e lido; responder, só nos grupos das empresas ligadas (ADR 0108).
	switch evt.Info.Chat.Server {
	case types.DefaultUserServer, types.HiddenUserServer, types.GroupServer:
	default:
		return "", false
	}
	if evt.Info.ID == "" {
		return "", false
	}
	return evt.Info.ID, true
}

// handleMessage normaliza e enfileira. NUNCA devolve erro para o whatsmeow: é
// um leitor passivo pendurado no fluxo da sessão, e nada aqui pode atrapalhar
// uma ligação em curso ou a conexão do WhatsApp.
func (s *Session) handleMessage(evt *events.Message) {
	defer func() {
		// A captura é acessório. Se ela estourar, a sessão — e as chamadas que
		// dependem dela — seguem como se a captura não existisse.
		if r := recover(); r != nil {
			s.log.Error("captura de mensagem entrou em panico", "erro", r)
		}
	}()

	eventID, ok := deveCapturar(evt)
	if !ok {
		s.log.Debug("mensagem ignorada pelo filtro",
			"grupo", evt.Info.IsGroup, "chat", evt.Info.Chat.Server)
		return
	}
	if !s.mgr.capturaLigada(s.id) {
		// Registra que HOUVE mensagem, mesmo sem capturar. Sem isto não há como
		// distinguir "o evento não chega" de "chega e o opt-in barra" — e foi
		// exatamente essa dúvida que travou o primeiro teste em 14/08/2026.
		// Estrangulado para não virar enxurrada num WhatsApp movimentado.
		s.avisarCapturaDesligada()
		return
	}
	eventID = idEventoEscopado(s.id, eventID)

	texto, ehTexto := textoDaMensagem(evt)
	tipo, midia, nomeArquivo, mimeTipo := "text", "", "", ""
	if !ehTexto {
		// Registra que houve algo, sem baixar o conteúdo automaticamente.
		tipo, midia = "media", tipoDaMidia(evt)
		texto = legendaDaMidia(evt)
		if midia == "audio" && !evt.Info.IsFromMe && s.mgr.audios != nil {
			// Só a referência, para o Zé baixar se autorizado (privado ADR 0103 ou grupo ativo).
			s.mgr.audios.guardar(eventID, evt.Message.GetAudioMessage(), time.Now())
		} else if midia == "document" {
			if doc := documentoDaMensagem(evt.Message); doc != nil {
				nomeArquivo = strings.TrimSpace(doc.GetFileName())
				mimeTipo = strings.TrimSpace(doc.GetMimetype())
				if !evt.Info.IsFromMe && s.mgr.midias != nil {
					s.mgr.midias.guardar(eventID, doc, nomeArquivo, mimeTipo, doc.GetFileLength(), time.Now())
				}
			}
		}
	}
	if len(texto) > textoMaxChars {
		texto = texto[:textoMaxChars]
	}
	if !evt.Info.IsFromMe && s.mgr != nil && s.mgr.citacoes != nil {
		resumo := texto
		if resumo == "" && midia != "" {
			resumo = "[" + midia + "]"
		}
		s.mgr.citacoes.guardar(
			eventID,
			evt.Info.ID,
			evt.Info.Sender.ToNonAD().String(),
			evt.Info.Chat.String(),
			resumo,
			time.Now(),
		)
	}

	telefone, lid := identidades(evt)
	direcao := "inbound"
	if evt.Info.IsFromMe {
		direcao = "outbound"
	}

	m := mensagemNormalizada{
		EventID:     eventID,
		SessionID:   s.id,
		Direction:   direcao,
		ChatJID:     evt.Info.Chat.String(),
		SenderJID:   evt.Info.Sender.String(),
		Phone:       telefone,
		LID:         lid,
		PushName:    evt.Info.PushName,
		ContactName: s.nomeNaAgenda(telefone, lid),
		Type:        tipo,
		Media:       midia,
		FileName:    nomeArquivo,
		MimeType:    mimeTipo,
		IsGroup:     evt.Info.Chat.Server == types.GroupServer,
		Content:     texto,
		OccurredAt:  evt.Info.Timestamp.UTC().Format(time.RFC3339),
	}
	if m.IsGroup {
		m.GroupName = s.nomeDoGrupo(evt.Info.Chat)
		if !evt.Info.IsFromMe && s.client != nil && s.client.Store != nil {
			proprios := []types.JID{s.client.Store.LID}
			if s.client.Store.ID != nil {
				proprios = append(proprios, *s.client.Store.ID)
			}
			m.CallsMe = chamaOZe(contextoDaMensagem(evt), proprios...)
		}
	}
	payload, err := json.Marshal(m)
	if err != nil {
		s.log.Error("mensagem nao normalizou", "erro", err)
		return
	}

	ctx, cancel := context.WithTimeout(s.mgr.appCtx, 5*time.Second)
	defer cancel()
	if err := enfileirar(ctx, s.mgr.db, eventID, s.id, string(payload)); err != nil {
		s.log.Error("mensagem nao entrou na outbox", "erro", err)
		return
	}
	avisarOutbox() // Zérvis (ADR 0102): a conversa com o Zé não espera o próximo tique
	// Info, nao Debug: o volume aqui e o de mensagens reais, e e o unico sinal
	// de que a captura esta viva. Sem numero de telefone no log — ele nao
	// acrescenta nada ao diagnostico e o log e lido por mais gente que o banco.
	s.log.Info("mensagem capturada", "direcao", direcao, "tipo", tipo)
}

// agendaDeContatos é a parte do store do whatsmeow com a agenda do celular, que o próprio
// whatsmeow sincroniza (app state) depois do pareamento: nada é pedido ao WhatsApp aqui.
type agendaDeContatos interface {
	GetContact(ctx context.Context, user types.JID) (types.ContactInfo, error)
}

func (s *Session) nomeNaAgenda(telefone, lid string) string {
	if s.client == nil || s.client.Store == nil || s.client.Store.Contacts == nil {
		return ""
	}
	ctx, cancel := context.WithTimeout(s.mgr.appCtx, 2*time.Second)
	defer cancel()
	return nomeNaAgenda(ctx, s.client.Store.Contacts, telefone, lid)
}

// nomeNaAgenda procura pelo número e pelo LID: a agenda guarda o contato pela forma que veio na
// sincronização, e uma não acha a outra. O nome completo; sem ele, o primeiro nome.
func nomeNaAgenda(ctx context.Context, agenda agendaDeContatos, telefone, lid string) string {
	if agenda == nil {
		return ""
	}
	var jids []types.JID
	if telefone != "" {
		jids = append(jids, types.NewJID(telefone, types.DefaultUserServer))
	}
	if lid != "" {
		jids = append(jids, types.NewJID(lid, types.HiddenUserServer))
	}
	for _, jid := range jids {
		info, err := agenda.GetContact(ctx, jid)
		if err != nil || !info.Found {
			continue
		}
		for _, nome := range []string{info.FullName, info.FirstName} {
			if nome = strings.TrimSpace(nome); nome != "" {
				return nome
			}
		}
	}
	return ""
}

// avisarCapturaDesligada diz, no maximo uma vez por minuto, que mensagens estao
// chegando e sendo descartadas por falta de autorizacao. E a diferenca entre
// "nao chega evento nenhum" e "chega e o opt-in barra" — sem isso, as duas
// situacoes sao o mesmo silencio.
func (s *Session) avisarCapturaDesligada() {
	s.msgMu.Lock()
	defer s.msgMu.Unlock()
	if time.Since(s.msgAvisoEm) < time.Minute {
		return
	}
	s.msgAvisoEm = time.Now()
	s.log.Info("mensagem recebida, mas o compartilhamento com o agente esta desligado")
}

// nomeDoGrupo é o assunto do grupo, consultado uma vez por grupo enquanto a sessão durar (a mesma
// consulta que o WhatsApp Web faz ao abrir um grupo). Falhou: fica sem nome, e tenta de novo
// depois de 10 minutos.
func (s *Session) nomeDoGrupo(grupo types.JID) string {
	s.msgMu.Lock()
	if s.grupos == nil {
		s.grupos = map[string]nomeGuardado{}
	}
	guardado, ok := s.grupos[grupo.String()]
	s.msgMu.Unlock()
	if ok && (guardado.nome != "" || time.Since(guardado.em) < 10*time.Minute) {
		return guardado.nome
	}
	nome := ""
	ctx, cancel := context.WithTimeout(s.mgr.appCtx, 5*time.Second)
	defer cancel()
	if info, err := s.client.GetGroupInfo(ctx, grupo); err == nil && info != nil {
		nome = strings.TrimSpace(info.Name)
	} else {
		s.log.Debug("nome do grupo indisponível", "erro", err)
	}
	s.msgMu.Lock()
	s.grupos[grupo.String()] = nomeGuardado{nome: nome, em: time.Now()}
	s.msgMu.Unlock()
	return nome
}

type nomeGuardado struct {
	nome string
	em   time.Time
}
