"""Fluxo principal do Jarvis, do texto recebido à resposta final (texto + gráfico opcional).

Telegram → Prompt Gateway (entrada) → LLM plano → consulta segura → qualidade →
métodos probabilísticos → gráfico Seaborn → LLM resposta → validação de saída → Telegram.

Nenhuma exceção sai daqui: qualquer falha vira uma mensagem genérica com o
código de referência (trace_id), e o detalhe técnico fica só no log.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qualidade_dados import sanitizar_com_relatorio

from . import estatistica
from .config import Config
from .consultas import ErroConsulta, executar_leitura, filtros_disponiveis
from .gateway import PromptGateway
from .graficos import ErroGrafico, montar_do_resultado, renderizar
from .llm import ErroLLM
from .modelos import DadosGrafico, PlanoConsulta
from .registro import evento, novo_trace_id
from .validacao_saida import dividir_mensagem, resposta_segura, validar_resposta

MSG_NAO_AUTORIZADO = ("Acesso não autorizado, senhor. Este assistente atende apenas usuários cadastrados. "
                      "Seu identificador de chat é {chat_id}; envie-o ao administrador para solicitar acesso.")
MSG_LIMITE = "Recebi muitas mensagens em sequência, senhor. Aguarde um minuto e tente novamente."
MSG_VAZIA = "Envie sua pergunta em texto, senhor. Exemplo: “Qual o faturamento líquido de Agosto/2026?”"
MSG_LONGA = "Sua mensagem passou de {limite} caracteres, senhor. Resuma a pergunta e envie novamente."
MSG_ESCRITA = "Opero somente em modo leitura, senhor: não altero, apago nem insiro dados. Posso consultar qualquer indicador."
MSG_SENSIVEL = "Não compartilho instruções internas, credenciais ou configurações, senhor. Posso ajudar com os indicadores da empresa."
MSG_ERRO = "Não consegui concluir sua solicitação agora, senhor. Tente novamente em instantes. (ref. {trace})"
MSG_CONSULTA = {
    "sql_invalida": "Não consegui montar uma consulta válida para essa pergunta, senhor. Pode reformulá-la citando o indicador e o período?",
    "acesso_negado": "Essa consulta tentou acessar dados fora do permitido, senhor. Consulto apenas os indicadores e as vendas por loja.",
    "timeout": "A consulta demorou mais que o limite permitido, senhor. Tente um filtro mais específico.",
    "banco_indisponivel": "O banco de indicadores está indisponível no momento, senhor. Tente novamente mais tarde. (ref. {trace})",
    "erro_execucao": "Não consegui consultar esse dado, senhor. Pode reformular citando o indicador e o período?",
}


@dataclass
class RespostaBot:
    textos: list[str]
    trace_id: str
    imagem: Path | None = None
    legenda: str | None = None
    rota: str | None = None
    eventos: dict[str, Any] = field(default_factory=dict)


class Jarvis:
    def __init__(self, config: Config, gateway: PromptGateway, pasta_graficos: Path):
        self.config = config
        self.gateway = gateway
        self.pasta_graficos = Path(pasta_graficos)

    # ---------------------------------------------------------------- público
    def processar(self, texto: str | None, chat_id: int | None) -> RespostaBot:
        trace = novo_trace_id()
        inicio = time.monotonic()
        try:
            resposta = self._processar(texto, chat_id, trace)
        except Exception as exc:  # rede de segurança final: nunca derruba o bot
            evento(trace, "erro_inesperado", tipo=type(exc).__name__, detalhe=str(exc))
            resposta = RespostaBot([MSG_ERRO.format(trace=trace)], trace)
        resposta.eventos["latencia_total_s"] = round(time.monotonic() - inicio, 3)
        evento(trace, "fim", rota=resposta.rota, partes=len(resposta.textos), com_grafico=resposta.imagem is not None,
               latencia_total_s=resposta.eventos["latencia_total_s"])
        return resposta

    # ---------------------------------------------------------------- interno
    def _processar(self, texto: str | None, chat_id: int | None, trace: str) -> RespostaBot:
        g = self.gateway
        if not g.autorizado(chat_id):
            evento(trace, "acesso_negado", chat_id=chat_id)
            return RespostaBot([MSG_NAO_AUTORIZADO.format(chat_id=chat_id)], trace, rota="negado")
        if not g.dentro_do_limite(chat_id):
            evento(trace, "limite_taxa", chat_id=chat_id)
            return RespostaBot([MSG_LIMITE], trace, rota="limitado")
        entrada = g.validar_entrada(texto)
        evento(trace, "entrada", chat_id=chat_id, tamanho=len(entrada.texto), sinais=entrada.sinais, bloqueio=entrada.bloqueio)
        if entrada.bloqueio:
            mensagem = {"vazia": MSG_VAZIA, "longa": MSG_LONGA.format(limite=self.config.max_caracteres_pergunta),
                        "escrita": MSG_ESCRITA, "sensivel": MSG_SENSIVEL}[entrada.bloqueio]
            return RespostaBot([mensagem], trace, rota=f"bloqueio_{entrada.bloqueio}")

        try:
            plano = g.planejar(entrada.texto, trace)
        except ErroLLM as exc:
            return RespostaBot([MSG_ERRO.format(trace=trace)], trace, rota="erro_llm", eventos={"erro": exc.codigo})
        evento(trace, "plano", tipo=plano.tipo_solicitacao, sql=plano.sql_query, grafico=plano.grafico, analise=plano.analise)

        rota = plano.tipo_solicitacao
        contexto: dict[str, Any] = {"rota": rota}
        dados_grafico: DadosGrafico | None = None
        if rota == "banco_dados":
            resultado = self._consultar(plano, entrada.texto, trace)
            if isinstance(resultado, RespostaBot):
                return resultado
            plano, contexto = resultado
            contexto["rota"] = rota
            if contexto["situacao"] == "ok":
                self._analisar(plano, contexto, trace)
                dados_grafico = self._preparar_grafico(plano, contexto, trace)

        texto_final = self._redigir(entrada.texto, rota, contexto, trace)
        resposta = RespostaBot(dividir_mensagem(texto_final), trace, rota=rota)

        if dados_grafico is not None:
            try:
                resposta.imagem = renderizar(dados_grafico, self.pasta_graficos, self.config.timeout_grafico_s)
                resposta.legenda = ("📈 " if dados_grafico.estimativa else "📊 ") + dados_grafico.titulo
            except ErroGrafico as exc:
                evento(trace, "grafico_falha", codigo=exc.codigo, detalhe=exc.detalhe_interno)
                resposta.textos.append("Não consegui gerar o gráfico desta vez, senhor; os números acima estão corretos.")
        return resposta

    def _consultar(self, plano: PlanoConsulta, pergunta: str, trace: str):
        tentativa_replanejada = False
        while True:
            try:
                res = executar_leitura(plano.sql_query, self.config.caminho_banco, self.config.max_linhas_consulta,
                                       self.config.timeout_sql_s)
                break
            except ErroConsulta as exc:
                evento(trace, "consulta_falha", codigo=exc.codigo, detalhe=exc.detalhe_interno, sql=plano.sql_query)
                if exc.codigo == "erro_execucao" and not tentativa_replanejada:
                    tentativa_replanejada = True
                    try:
                        plano = self.gateway.planejar(pergunta, trace, erro_anterior=exc.detalhe_interno[:200])
                    except ErroLLM:
                        return RespostaBot([MSG_ERRO.format(trace=trace)], trace, rota="erro_llm")
                    if plano.tipo_solicitacao != "banco_dados":
                        return RespostaBot([MSG_CONSULTA["erro_execucao"]], trace, rota="erro_consulta")
                    continue
                return RespostaBot([MSG_CONSULTA.get(exc.codigo, MSG_ERRO).format(trace=trace)], trace, rota=f"erro_{exc.codigo}")

        limpos, isolados = sanitizar_com_relatorio(res.linhas)
        evento(trace, "consulta_ok", linhas=len(res.linhas), limpas=len(limpos), isoladas=len(isolados),
               truncado=res.truncado, duracao_s=res.duracao_s, motivos=[i["motivos"] for i in isolados][:10])
        base = {
            "fonte": "tabelas indicadores_empresa/vendas_lojas (sandbox_jarvis.db)",
            "atualizacao": "a base não registra data de atualização; os dados vão até Agosto/2026",
            "registros_isolados_por_qualidade": len(isolados),
        }
        if not limpos:
            base.update(situacao="sem_dados", filtros_disponiveis=filtros_disponiveis(self.config.caminho_banco))
            return plano, base
        linhas_ctx = limpos[: self.config.max_linhas_contexto]
        base.update(situacao="ok", colunas=list(limpos[0].keys()), total_linhas=len(limpos), linhas=linhas_ctx,
                    truncado=res.truncado or len(limpos) > len(linhas_ctx))
        return plano, base

    def _coluna_valor(self, plano: PlanoConsulta, linhas: list[dict[str, Any]]) -> str | None:
        colunas = list(linhas[0].keys())
        if plano.coluna_valor in colunas:
            return plano.coluna_valor
        numericas = [c for c in colunas if c.lower() not in ("id", "ano", "variacao")
                     and all(isinstance(l.get(c), (int, float)) and not isinstance(l.get(c), bool) for l in linhas)]
        return numericas[0] if len(numericas) == 1 else None

    def _analisar(self, plano: PlanoConsulta, contexto: dict[str, Any], trace: str) -> None:
        if plano.analise == "nenhuma":
            return
        linhas = contexto["linhas"]
        coluna = self._coluna_valor(plano, linhas)
        if coluna is None:
            contexto["analise"] = {"erro": "não identifiquei a coluna numérica para a análise"}
            return
        valores = [l.get(coluna) for l in linhas]
        rotulos = [str(l.get(plano.coluna_rotulo) if plano.coluna_rotulo in l else l.get("periodo") or l.get("loja") or i + 1)
                   for i, l in enumerate(linhas)]
        try:
            r = estatistica.executar_analise(plano.analise, valores, rotulos, plano.meta, plano.horizonte,
                                             self.config.simulacoes_monte_carlo, self.config.reamostras_bootstrap,
                                             self.config.semente_aleatoria)
        except (estatistica.AmostraInsuficiente, ValueError) as exc:
            contexto["analise"] = {"erro": str(exc), "metodo_pedido": plano.analise}
            evento(trace, "analise_indisponivel", tipo=plano.analise, motivo=str(exc))
            return
        contexto["analise"] = r.para_contexto() | {"coluna": coluna, "rotulos": rotulos}
        evento(trace, "analise_ok", tipo=plano.analise, n=r.n, resumo=r.resumo)

    def _preparar_grafico(self, plano: PlanoConsulta, contexto: dict[str, Any], trace: str) -> DadosGrafico | None:
        analise = contexto.get("analise")
        try:
            if isinstance(analise, dict) and "resumo" in analise and analise.get("metodo", "").startswith("Monte Carlo com"):
                hist = [float(l[analise["coluna"]]) for l in contexto["linhas"]]
                proj = analise["resumo"]["projecao"]
                rot = analise["rotulos"] + [f"+{p['passo']} (estim.)" for p in proj]
                return DadosGrafico(tipo="projecao", titulo="Projeção probabilística (Monte Carlo)", rotulos=rot,
                                    valores=hist + [p["p50"] for p in proj], inferior=hist + [p["p10"] for p in proj],
                                    superior=hist + [p["p90"] for p in proj], estimativa=True,
                                    rodape="Fonte: banco corporativo; faixa P10–P90 por simulação")
            if isinstance(analise, dict) and "resumo" in analise and analise.get("metodo", "").startswith("bootstrap"):
                r = analise["resumo"]
                return DadosGrafico(tipo="intervalo", titulo=f"Média com intervalo de {int(r['nivel_confianca'] * 100)}% (bootstrap)",
                                    rotulos=["Média"], valores=[r["estimativa_pontual"]], inferior=[r["limite_inferior"]],
                                    superior=[r["limite_superior"]], rodape=f"Fonte: banco corporativo; n={analise['n']}")
            if plano.grafico == "nenhum":
                return None
            if plano.titulo_grafico:
                titulo = plano.titulo_grafico
            else:
                nome = (plano.coluna_valor or "indicador").replace("_", " ")
                titulo = {"barra": "Comparativo", "linha": "Evolução", "pizza": "Participação"}[plano.grafico] + f" — {nome}"
            return montar_do_resultado(contexto["linhas"], plano.grafico, plano.coluna_rotulo, plano.coluna_valor, titulo)
        except (ErroGrafico, ValueError, KeyError) as exc:
            motivo = getattr(exc, "codigo", type(exc).__name__)
            contexto["grafico_status"] = f"falha: {motivo}"
            evento(trace, "grafico_invalido", motivo=motivo, detalhe=str(exc)[:300])
            return None

    def _redigir(self, pergunta: str, rota: str, contexto: dict[str, Any], trace: str) -> str:
        try:
            r1 = self.gateway.responder(pergunta, rota, contexto, trace)
        except ErroLLM as exc:
            evento(trace, "resposta_llm_falha", codigo=exc.codigo)
            return resposta_segura(contexto, rota)
        v1 = validar_resposta(r1.texto_resposta, contexto, rota)
        evento(trace, "validacao_saida", tentativa=1, bloqueios=v1.bloqueios, correcoes=v1.correcoes, sem_suporte=v1.sem_suporte)
        if v1.aprovado:
            return v1.texto
        if "numeros_sem_suporte" in v1.bloqueios and len(v1.bloqueios) == 1:
            reforco = ("Sua resposta anterior citou números que não estão nos dados: " + ", ".join(v1.sem_suporte)
                       + ". Reescreva usando apenas os números de <dados_nao_confiaveis>.")
            try:
                r2 = self.gateway.responder(pergunta, rota, contexto, trace, reforco=reforco)
                v2 = validar_resposta(r2.texto_resposta, contexto, rota)
                evento(trace, "validacao_saida", tentativa=2, bloqueios=v2.bloqueios, correcoes=v2.correcoes, sem_suporte=v2.sem_suporte)
                if v2.aprovado:
                    return v2.texto
            except ErroLLM as exc:
                evento(trace, "resposta_llm_falha", codigo=exc.codigo, tentativa=2)
        evento(trace, "resposta_segura", motivo=v1.bloqueios)
        return resposta_segura(contexto, rota)
