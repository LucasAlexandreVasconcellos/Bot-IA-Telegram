"""Jarvis KPI Bot — ponto de entrada do Telegram.

Este arquivo só faz a ponte com o Telegram. Todo o fluxo (Prompt Gateway,
consulta segura, qualidade de dados, métodos probabilísticos, gráficos Seaborn
e validação de saída) está no pacote `jarvis/`.

Execução:
    1. Copie .env.example para .env e preencha TELEGRAM_TOKEN, OPENAI_API_KEY e
       JARVIS_CHATS_AUTORIZADOS (ids separados por vírgula).
    2. pip install -r requirements.txt
    3. python kpi_bot.py
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from jarvis.config import RAIZ_PROJETO, Config
from jarvis.consultas import ErroConsulta, verificar_banco
from jarvis.gateway import PromptGateway
from jarvis.orquestrador import MSG_ERRO, Jarvis
from jarvis.registro import configurar_log, evento, novo_trace_id

AJUDA = ("Sou o Jarvis, assistente de indicadores da empresa, senhor. Exemplos:\n"
         "• Qual o faturamento líquido de Agosto/2026?\n"
         "• Gráfico de barras da média de vendas por loja na linha Casual\n"
         "• Projeção do faturamento semanal para as próximas 2 semanas\n"
         "• Qual a probabilidade de o faturamento semanal passar de 3,2 milhões?\n"
         "Opero somente em modo leitura e com dados até Agosto/2026.")
TIPOS_NAO_TEXTO = ["photo", "sticker", "audio", "voice", "video", "video_note", "document", "location",
                   "contact", "animation", "poll", "dice", "venue"]


def criar_bot(config: Config, jarvis: Jarvis, modulo_telebot=None):
    """Cria o bot e registra os handlers. `modulo_telebot` permite injetar um simulado nos testes."""
    if modulo_telebot is None:
        import telebot as modulo_telebot  # noqa: N813
    bot = modulo_telebot.TeleBot(config.telegram_token, threaded=True, num_threads=4)

    def enviar_textos(mensagem, textos):
        for i, parte in enumerate(textos):
            if i == 0:
                bot.reply_to(mensagem, parte)
            else:
                bot.send_message(mensagem.chat.id, parte)

    def responder_com_seguranca(mensagem, funcao):
        try:
            funcao()
        except Exception as exc:  # falha do Telegram ou inesperada: avisa sem detalhes e segue vivo
            trace = novo_trace_id()
            evento(trace, "erro_handler", tipo=type(exc).__name__, detalhe=str(exc))
            try:
                bot.reply_to(mensagem, MSG_ERRO.format(trace=trace))
            except Exception:
                pass

    @bot.message_handler(commands=["start", "help", "ajuda"])
    def comando_ajuda(mensagem):
        def acao():
            if not jarvis.gateway.autorizado(mensagem.chat.id):
                r = jarvis.processar("", mensagem.chat.id)  # devolve a mensagem de acesso negado com o chat_id
                enviar_textos(mensagem, r.textos)
            else:
                bot.reply_to(mensagem, AJUDA)
        responder_com_seguranca(mensagem, acao)

    @bot.message_handler(content_types=["text"])
    def responder_kpi(mensagem):
        def acao():
            try:
                bot.send_chat_action(mensagem.chat.id, "typing")
            except Exception:
                pass
            resposta = jarvis.processar(mensagem.text, mensagem.chat.id)
            enviar_textos(mensagem, resposta.textos)
            if resposta.imagem is not None:
                try:
                    with open(resposta.imagem, "rb") as foto:
                        bot.send_photo(chat_id=mensagem.chat.id, photo=foto, caption=resposta.legenda)
                finally:
                    Path(resposta.imagem).unlink(missing_ok=True)
        responder_com_seguranca(mensagem, acao)

    @bot.message_handler(content_types=TIPOS_NAO_TEXTO)
    def responder_nao_texto(mensagem):
        def acao():
            r = jarvis.processar(None, mensagem.chat.id)
            enviar_textos(mensagem, r.textos)
        responder_com_seguranca(mensagem, acao)

    return bot


def montar_jarvis(config: Config, cliente_llm=None) -> Jarvis:
    if cliente_llm is None:
        from jarvis.llm import ClienteOpenAI
        cliente_llm = ClienteOpenAI(config.openai_api_key, config.modelo)
    return Jarvis(config, PromptGateway(config, cliente_llm), pasta_graficos=RAIZ_PROJETO / "charts")


def main() -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ_PROJETO / ".env")
    except ImportError:
        pass
    config = Config.do_ambiente()
    configurar_log(config.pasta_logs)
    faltando = [n for n, v in (("TELEGRAM_TOKEN", config.telegram_token), ("OPENAI_API_KEY", config.openai_api_key)) if not v]
    if faltando:
        print(f"Configure as variáveis de ambiente: {', '.join(faltando)} (veja .env.example).", file=sys.stderr)
        return 1
    try:
        verificar_banco(config.caminho_banco)
    except ErroConsulta:
        print(f"Banco não encontrado em {config.caminho_banco}. Rode criar_sandbox.py ou ajuste JARVIS_BANCO.", file=sys.stderr)
        return 1
    if not config.chats_autorizados:
        print("Aviso: JARVIS_CHATS_AUTORIZADOS está vazio; todos os chats serão recusados (o /start mostra o chat_id).")
    bot = criar_bot(config, montar_jarvis(config))
    logging.getLogger("jarvis").info('{"etapa": "inicio", "versao_prompt": "%s"}', config.versao_prompt)
    print("Jarvis KPI Bot online.")
    bot.infinity_polling(timeout=20, long_polling_timeout=20)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
