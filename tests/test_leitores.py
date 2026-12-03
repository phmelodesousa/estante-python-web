import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

import banco
import criar_banco
from tests.ajuda import cliente_logado
from app import app


class LeitoresTest(unittest.TestCase):
    """Aponta o banco para um arquivo temporário: nunca toca no estante.db."""

    def setUp(self):
        self.fd, self.caminho = tempfile.mkstemp(suffix=".db")
        criar_banco.criar(self.caminho)
        patcher = mock.patch.object(banco, "CAMINHO_PADRAO", self.caminho)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = cliente_logado()

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.caminho)

    def leitor(self, nome):
        with closing(sqlite3.connect(self.caminho)) as con:
            con.row_factory = sqlite3.Row
            return con.execute("SELECT * FROM leitores WHERE nome = ?", (nome,)).fetchone()

    def total(self):
        return len(banco.listar_leitores())

    def dados(self, **extra):
        base = {"nome": "Diego Rocha", "email": "diego@exemplo.com", "telefone": "(41) 94444-4444"}
        base.update(extra)
        return base

    def pegar(self, url):
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return resposta.get_data(as_text=True)

    # ---------- lista e busca ----------

    def test_lista_os_3_leitores_da_semente(self):
        html = self.pegar("/leitores")
        for nome in ("Ana Souza", "Bruno Lima", "Carla Mendes"):
            self.assertIn(nome, html)
        self.assertEqual(html.count("<tr>"), 4)  # cabeçalho + 3

    def test_busca_por_nome_e_mantem_o_termo(self):
        html = self.pegar("/leitores?q=ana")
        self.assertIn("Ana Souza", html)
        self.assertNotIn("Bruno Lima", html)
        self.assertIn('value="ana"', html)

    def test_busca_sem_resultado_mostra_estado_vazio(self):
        html = self.pegar("/leitores?q=xyzxyz")
        self.assertIn("Nenhum leitor encontrado", html)
        self.assertNotIn("<table", html)

    def test_injecao_de_sql_na_busca_nao_lista_tudo_nem_quebra(self):
        html = self.pegar("/leitores?q=' OR 1=1 --")
        self.assertIn("Nenhum leitor encontrado", html)
        self.assertEqual(self.total(), 3)

    def test_menu_leitores_fica_ativo(self):
        html = self.pegar("/leitores")
        self.assertRegex(html, r'menu-item ativo"\s*href="/leitores"')

    # ---------- cadastro ----------

    def test_cadastrar_aparece_na_lista_com_flash(self):
        resposta = self.client.post("/leitores/novo", data=self.dados())
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/leitores"))
        html = self.pegar("/leitores")
        self.assertIn("Diego Rocha", html)
        self.assertIn("flash-sucesso", html)
        self.assertIn("cadastrado", html)

    def test_email_e_salvo_em_minusculas_e_telefone_e_opcional(self):
        self.client.post("/leitores/novo", data=self.dados(email="DIEGO@Exemplo.com", telefone=""))
        leitor = self.leitor("Diego Rocha")
        self.assertEqual(leitor["email"], "diego@exemplo.com")
        self.assertIsNone(leitor["telefone"])

    def test_nome_vazio_nao_salva_e_mantem_o_digitado(self):
        resposta = self.client.post("/leitores/novo", data=self.dados(nome="  "))
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("Informe o nome.", html)
        self.assertIn('value="diego@exemplo.com"', html)
        self.assertEqual(self.total(), 3)

    def test_email_invalido_nao_salva(self):
        for ruim in ("", "semarroba", "a@b", "a b@c.com"):
            resposta = self.client.post("/leitores/novo", data=self.dados(email=ruim))
            self.assertEqual(resposta.status_code, 200, ruim)
            self.assertIn("mensagem-erro", resposta.get_data(as_text=True), ruim)
        self.assertEqual(self.total(), 3)

    def test_email_duplicado_volta_ao_formulario_sem_derrubar(self):
        for repetido in ("ana@exemplo.com", "ANA@Exemplo.com"):
            resposta = self.client.post("/leitores/novo", data=self.dados(email=repetido))
            self.assertEqual(resposta.status_code, 200, repetido)
            html = resposta.get_data(as_text=True)
            self.assertIn("Já existe um leitor com este e-mail.", html)
            self.assertIn('value="Diego Rocha"', html)  # o digitado fica
        self.assertEqual(self.total(), 3)

    # ---------- edição ----------

    def test_editar_abre_preenchido(self):
        ana = self.leitor("Ana Souza")
        html = self.pegar(f"/leitores/{ana['id']}/editar")
        self.assertIn('value="Ana Souza"', html)
        self.assertIn('value="ana@exemplo.com"', html)
        self.assertIn('value="(11) 91111-1111"', html)

    def test_editar_salva_e_pode_manter_o_proprio_email(self):
        ana = self.leitor("Ana Souza")
        resposta = self.client.post(
            f"/leitores/{ana['id']}/editar",
            data=self.dados(nome="Ana S. Souza", email="ana@exemplo.com"),
        )
        self.assertEqual(resposta.status_code, 302)
        html = self.pegar("/leitores")  # o flash some depois da primeira visita
        self.assertIn("Ana S. Souza", html)
        self.assertIn("atualizado", html)

    def test_editar_para_email_de_outro_leitor_e_barrado(self):
        ana = self.leitor("Ana Souza")
        resposta = self.client.post(
            f"/leitores/{ana['id']}/editar",
            data=self.dados(nome="Ana Souza", email="bruno@exemplo.com"),
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Já existe um leitor com este e-mail.", resposta.get_data(as_text=True))
        self.assertEqual(self.leitor("Ana Souza")["email"], "ana@exemplo.com")

    def test_leitor_inexistente_da_404(self):
        for rota in ("editar", "excluir"):
            self.assertEqual(self.client.get(f"/leitores/999/{rota}").status_code, 404)
            self.assertEqual(self.client.post(f"/leitores/999/{rota}", data=self.dados()).status_code, 404)

    # ---------- exclusão ----------

    def cadastrar_novo(self):
        self.client.post("/leitores/novo", data=self.dados())
        return self.leitor("Diego Rocha")

    def test_excluir_leitor_sem_historico(self):
        novo = self.cadastrar_novo()
        html = self.pegar(f"/leitores/{novo['id']}/excluir")
        self.assertIn("Tem certeza", html)
        self.assertIsNotNone(self.leitor("Diego Rocha"))  # GET não apaga
        resposta = self.client.post(f"/leitores/{novo['id']}/excluir")
        self.assertEqual(resposta.status_code, 302)
        self.assertIsNone(self.leitor("Diego Rocha"))
        html = self.pegar("/leitores")
        self.assertNotIn("<td>Diego Rocha</td>", html)
        self.assertIn("flash-erro", html)

    def test_leitor_com_historico_mostra_a_trava_sem_botao(self):
        ana = self.leitor("Ana Souza")
        html = self.pegar(f"/leitores/{ana['id']}/excluir")
        self.assertIn("não pode ser excluído", html)
        self.assertEqual(html.count("<form"), 1)  # só o Sair do menu: sem formulário de exclusão
        self.assertNotIn("botao-perigo", html)

    def test_trava_na_rota_post_e_no_banco_inclusive_com_emprestimo_devolvido(self):
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:
                con.execute("UPDATE emprestimos SET data_devolucao = '2026-01-01'")
        ana = self.leitor("Ana Souza")
        resposta = self.client.post(f"/leitores/{ana['id']}/excluir")
        self.assertEqual(resposta.status_code, 409)
        self.assertIn("flash-erro", resposta.get_data(as_text=True))
        self.assertIsNotNone(self.leitor("Ana Souza"))
        self.assertFalse(banco.excluir_leitor(ana["id"]))
        self.assertEqual(self.total(), 3)


if __name__ == "__main__":
    unittest.main()
