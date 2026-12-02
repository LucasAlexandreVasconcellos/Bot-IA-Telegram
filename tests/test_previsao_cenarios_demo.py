"""Regressões para previsões com mês abreviado, cenários e massa sintética."""
import tempfile
import unittest
import sqlite3
from contextlib import closing
from pathlib import Path
from jarvis_bot.series_temporais import corrigir_filtro_periodo, ordenar_serie
from jarvis_bot.massa_demonstracao import criar_demo, gerar_massa_dados
from jarvis_bot.metodos_probabilisticos import simular_cenarios, extrair_valores
from jarvis_bot import estatistica
from jarvis_bot.seed import popular_sqlite
from jarvis_bot.mcp_client import ClienteMCPBanco
from tests.test_integracao_e2e_gateway_estatistica import BaseAgente, _rot, _resp


class TestPrevisaoDados(unittest.TestCase):
    def test_filtro_semanal_abreviado(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = popular_sqlite(Path(tmp) / 'base.db')
            mcp = ClienteMCPBanco(use_mcp=False, database_url=f'sqlite:///{db.as_posix()}')
            sql = "SELECT periodo, valor_monetario FROM indicadores_empresa WHERE metrica LIKE '%Faturamento%' AND tipo_periodo = 'Semanal' AND periodo LIKE '%Agosto/2026%' ORDER BY id"
            r = mcp.consultar_sql(corrigir_filtro_periodo(sql))
            self.assertEqual(r['status'], 'ok')
            self.assertEqual([x['valor_monetario'] for x in r['dados']], [2.8, 3.1, 3.5, 3.0])
            p = estatistica.projecao_monte_carlo([x['valor_monetario'] for x in r['dados']], horizonte=2)
            self.assertEqual(len(p.resumo['projecao']), 2)

    def test_ordenacao_e_rejeicao_de_series(self):
        p, tipo = ordenar_serie([('Março/2026', 3), ('Jan/2026', 1), ('Fevereiro/2026', 2)])
        self.assertEqual([v for _,v in p], [1,2,3])
        self.assertEqual(tipo, 'Mensal')
        for rot in [('2026','Jan/2026','Fev/2026'), ('Jan/2026','Jan/2026','Mar/2026'), ('Jan/2026','Mar/2026','Abr/2026')]:
            with self.assertRaises(ValueError):
                ordenar_serie(list(zip(rot,[1,2,3])))

    def test_cenarios_e_extracao(self):
        self.assertEqual([v for _,v in extrair_valores([{'x': None}, {'x': '3.1'}, {'x': float('nan')}, {'x': True}], 'x')], [3.1])
        r = simular_cenarios([1,2,3,4])
        c = r['cenarios']
        self.assertAlmostEqual(sum(v['peso_heuristico'] for v in c.values()), 1)
        self.assertLess(c['pessimista']['valor_estimado'], c['base']['valor_estimado'])
        self.assertTrue(estatistica.executar_analise('cenarios', [1,2,3,4]).estimativa)
        with self.assertRaises(ValueError):
            simular_cenarios([1])

    def test_massa_demo_sem_sobrescrever(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = criar_demo(Path(tmp) / 'sandbox_jarvis_demo.db')
            with closing(sqlite3.connect(db)) as conn:
                n = conn.execute('SELECT COUNT(*) FROM indicadores_empresa').fetchone()[0]
                self.assertGreater(n, 1700)
                mensal = conn.execute("SELECT valor_monetario FROM indicadores_empresa WHERE metrica='Faturamento Líquido' AND periodo='Agosto/2026'").fetchone()[0]
                semanal = conn.execute("SELECT SUM(valor_monetario) FROM indicadores_empresa WHERE metrica='Faturamento Líquido' AND tipo_periodo='Semanal'").fetchone()[0]
                self.assertAlmostEqual(mensal, semanal, places=2)
                self.assertGreater(conn.execute('SELECT COUNT(*) FROM vendas_lojas').fetchone()[0], 0)
            with self.assertRaises(FileExistsError):
                criar_demo(db)

    def test_gerador_reprodutivel(self):
        d = gerar_massa_dados(2025, 2026)
        self.assertEqual(d, gerar_massa_dados(2025, 2026))
        self.assertEqual(len(d), 312)


class TestPrevisaoAgente(BaseAgente):
    def test_previsao_com_filtro_extenso_e_sintese_contraditoria(self):
        sql = "SELECT periodo, valor_monetario FROM indicadores_empresa WHERE metrica LIKE '%Faturamento%' AND tipo_periodo = 'Semanal' AND periodo LIKE '%Agosto/2026%' ORDER BY id"
        ag = self.agente([_rot(sql, analise='projecao', horizonte=2, coluna_valor='valor_monetario', coluna_rotulo='periodo'), _resp('Não posso realizar previsão, senhor.')])
        # Evita custo de renderização neste teste específico; gráficos reais têm testes próprios.
        ag.renderizador_grafico = lambda grafico: self.graficos.append(grafico) or 'demo.png'
        turno = ag.processar_pergunta('Projete duas semanas do faturamento semanal de agosto de 2026')
        self.assertIn('ESTIMATIVA', turno.texto_resposta)
        self.assertIn('+2 semana', turno.texto_resposta)
        self.assertEqual(len(self.graficos[-1].valores_y), 6)
        self.assertTrue(self.graficos[-1].estimativa)
