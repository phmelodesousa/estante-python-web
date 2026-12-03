import os
import re
from datetime import date

from functools import wraps

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import banco
import regras

app = Flask(__name__)
# O flash() e a session guardam dados num cookie assinado, e isso precisa de uma chave secreta.
# Em produção, defina a variável de ambiente SECRET_KEY (o valor padrão é só para rodar em casa).
app.secret_key = os.environ.get("SECRET_KEY", "chave-de-desenvolvimento-troque-depois")


def login_required(funcao):
    """Barra quem não fez login. Use SEMPRE abaixo do @app.route."""

    @wraps(funcao)
    def verificar(*args, **kwargs):
        if "usuario" not in session:
            flash("Faça login para continuar.", "erro")
            return redirect(url_for("login"))
        return funcao(*args, **kwargs)

    return verificar


@app.route("/login", methods=["GET", "POST"])
def login():
    if "usuario" in session:
        return redirect(url_for("painel"))

    if request.method == "POST":
        usuario = request.form.get("usuario", "").strip()
        senha = request.form.get("senha", "")

        if usuario == "" or senha == "":
            return render_template("login.html", erro="Informe usuário e senha.", usuario=usuario)

        linha = banco.buscar_usuario(usuario)
        # Mesma mensagem para usuário inexistente e senha errada: não revela qual dos dois falhou.
        if linha is None or not check_password_hash(linha["senha_hash"], senha):
            return render_template("login.html", erro="Usuário ou senha inválidos.", usuario=usuario)

        session.clear()
        session["usuario"] = linha["nome"]
        flash("Login realizado!", "sucesso")
        return redirect(url_for("painel"))
    return render_template("login.html", usuario="")


@app.route("/logout", methods=["POST"])  # só POST: sair não é um link que se clica sem querer
@login_required
def logout():
    session.clear()
    flash("Você saiu.", "sucesso")
    return redirect(url_for("login"))


@app.template_filter("data_br")
def formatar_data(valor):
    """Único lugar que formata data para a tela: AAAA-MM-DD (banco) -> dd/mm/aaaa."""
    if not valor:
        return "—"
    return date.fromisoformat(valor).strftime("%d/%m/%Y")


@app.route("/")
@login_required
def painel():
    hoje = date.today()
    return render_template(
        "painel.html",
        resumo=banco.resumo_painel(hoje),
        atrasados=banco.listar_atrasados(hoje),
        recentes=banco.listar_emprestimos("todos", hoje, limite=5),
    )


@app.route("/livros")
@login_required
def livros():
    busca = request.args.get("q", "").strip()
    return render_template(
        "livros/lista.html", livros=banco.listar_livros(busca), busca=busca
    )


def validar_livro(form):
    """Valida o formulário de livro. Devolve (valores digitados, dados prontos, erros)."""
    valores = {
        campo: form.get(campo, "").strip()
        for campo in ("titulo", "autor", "ano", "exemplares")
    }
    erros = {}
    dados = {"titulo": valores["titulo"], "autor": valores["autor"], "ano": None}

    if not valores["titulo"]:
        erros["titulo"] = "Informe o título."
    if not valores["autor"]:
        erros["autor"] = "Informe o autor."

    if valores["ano"]:  # o ano é opcional
        ano_atual = date.today().year
        try:
            dados["ano"] = int(valores["ano"])
        except ValueError:
            erros["ano"] = "O ano deve ser um número inteiro."
        else:
            if not 1 <= dados["ano"] <= ano_atual:
                erros["ano"] = f"Informe um ano entre 1 e {ano_atual}."

    try:
        dados["exemplares"] = int(valores["exemplares"])
    except ValueError:
        erros["exemplares"] = "Informe a quantidade de exemplares (número inteiro)."
    else:
        if dados["exemplares"] < 1:
            erros["exemplares"] = "Informe pelo menos 1 exemplar."

    return valores, dados, erros


def mostrar_formulario_livro(titulo_pagina, valores, erros=None, emprestados=None):
    if erros:
        flash("Corrija os campos destacados.", "erro")
    return render_template(
        "livros/form.html",
        titulo_pagina=titulo_pagina,
        valores=valores,
        erros=erros or {},
        emprestados=emprestados,
    )


@app.route("/livros/novo", methods=["GET", "POST"])
@login_required
def novo_livro():
    if request.method == "GET":
        return mostrar_formulario_livro(
            "Novo livro", {"titulo": "", "autor": "", "ano": "", "exemplares": "1"}
        )

    valores, dados, erros = validar_livro(request.form)
    if erros:
        return mostrar_formulario_livro("Novo livro", valores, erros)

    banco.criar_livro(dados["titulo"], dados["autor"], dados["ano"], dados["exemplares"])
    flash(f"Livro “{dados['titulo']}” cadastrado.", "sucesso")
    return redirect(url_for("livros"))


@app.route("/livros/<int:livro_id>/editar", methods=["GET", "POST"])
@login_required
def editar_livro(livro_id):
    livro = banco.obter_livro(livro_id)
    if livro is None:
        abort(404)
    emprestados = livro["exemplares"] - livro["disponiveis"]
    titulo_pagina = "Editar livro"

    if request.method == "GET":
        valores = {
            "titulo": livro["titulo"],
            "autor": livro["autor"],
            "ano": "" if livro["ano"] is None else str(livro["ano"]),
            "exemplares": str(livro["exemplares"]),
        }
        return mostrar_formulario_livro(titulo_pagina, valores, emprestados=emprestados)

    valores, dados, erros = validar_livro(request.form)
    if "exemplares" not in erros and dados["exemplares"] < emprestados:
        erros["exemplares"] = (
            f"Há {emprestados} exemplar(es) emprestado(s) agora: "
            f"o total não pode ser menor que isso."
        )
    if erros:
        return mostrar_formulario_livro(titulo_pagina, valores, erros, emprestados)

    banco.atualizar_livro(
        livro_id, dados["titulo"], dados["autor"], dados["ano"], dados["exemplares"]
    )
    flash(f"Livro “{dados['titulo']}” atualizado.", "sucesso")
    return redirect(url_for("livros"))


@app.route("/livros/<int:livro_id>/excluir", methods=["GET", "POST"])
@login_required
def excluir_livro(livro_id):
    livro = banco.obter_livro(livro_id)
    if livro is None:
        abort(404)

    if request.method == "POST":
        # A trava mora no DELETE do banco: se houver empréstimo, nada é apagado.
        if banco.excluir_livro(livro_id):
            flash(f"Livro “{livro['titulo']}” excluído.", "erro")
            return redirect(url_for("livros"))
        flash("Não foi possível excluir: este livro tem empréstimos no histórico.", "erro")
        status = 409
    else:
        status = 200

    emprestimos = banco.contar_emprestimos_do_livro(livro_id)
    return render_template(
        "livros/excluir.html", livro=livro, emprestimos=emprestimos
    ), status


# ------------------------------------------------------------- empréstimos


@app.route("/emprestimos")
@login_required
def emprestimos():
    filtro = request.args.get("status", "todos")
    if filtro not in banco.FILTROS_EMPRESTIMOS:  # valor desconhecido cai em "todos"
        filtro = "todos"
    return render_template(
        "emprestimos/lista.html",
        emprestimos=banco.listar_emprestimos(filtro, date.today()),
        filtro=filtro,
    )


@app.route("/emprestimos/<int:emprestimo_id>/devolver", methods=["POST"])
@login_required
def devolver_emprestimo(emprestimo_id):
    # Só POST: abrir este endereço pelo navegador (GET) responde 405 e não devolve nada.
    try:
        emprestimo = banco.registrar_devolucao(emprestimo_id, date.today())
    except banco.EmprestimoNaoEncontrado:
        abort(404)
    except banco.EmprestimoJaDevolvido:
        flash("Este empréstimo já foi devolvido.", "erro")
    else:
        flash(f"“{emprestimo['livro']}” devolvido por {emprestimo['leitor']}.", "sucesso")

    # Volta para o mesmo filtro em que a pessoa estava.
    filtro = request.form.get("status", "todos")
    if filtro not in banco.FILTROS_EMPRESTIMOS or filtro == "todos":
        return redirect(url_for("emprestimos"))
    return redirect(url_for("emprestimos", status=filtro))


def mostrar_formulario_emprestimo(valores, erros=None):
    if erros:
        flash("Corrija os campos destacados.", "erro")
    hoje = date.today()
    return render_template(
        "emprestimos/form.html",
        livros=banco.listar_livros_disponiveis(),
        leitores=banco.listar_leitores(),
        valores=valores,
        erros=erros or {},
        data_prevista=regras.calcular_data_prevista(hoje).isoformat(),
        prazo=regras.PRAZO_DIAS,
    )


def como_inteiro(texto):
    try:
        return int(texto)
    except ValueError:
        return None


@app.route("/emprestimos/novo", methods=["GET", "POST"])
@login_required
def novo_emprestimo():
    if request.method == "GET":
        return mostrar_formulario_emprestimo({"livro_id": "", "leitor_id": ""})

    # Só os dois ids vêm do formulário. Datas e disponibilidade são do servidor.
    valores = {
        "livro_id": request.form.get("livro_id", "").strip(),
        "leitor_id": request.form.get("leitor_id", "").strip(),
    }
    erros = {}
    livro = banco.obter_livro(como_inteiro(valores["livro_id"]) or 0)
    leitor = banco.obter_leitor(como_inteiro(valores["leitor_id"]) or 0)
    if livro is None:
        erros["livro_id"] = "Escolha um livro da lista."
    if leitor is None:
        erros["leitor_id"] = "Escolha um leitor da lista."

    if not erros:
        hoje = date.today()
        prevista = regras.calcular_data_prevista(hoje)
        try:
            banco.registrar_emprestimo(
                livro["id"], leitor["id"], hoje, prevista, regras.MAX_EMPRESTIMOS_ATIVOS
            )
        except banco.LivroSemExemplar:
            erros["livro_id"] = "Este livro não tem exemplar disponível no momento."
        except banco.LeitorNoLimite:
            erros["leitor_id"] = (
                f"Este leitor já tem {regras.MAX_EMPRESTIMOS_ATIVOS} empréstimos ativos. "
                "Ele precisa devolver um livro antes."
            )
    if erros:
        return mostrar_formulario_emprestimo(valores, erros)

    flash(
        f"“{livro['titulo']}” emprestado a {leitor['nome']}. "
        f"Devolução até {formatar_data(prevista.isoformat())}.",
        "sucesso",
    )
    return redirect(url_for("emprestimos"))


# ---------------------------------------------------------------- leitores


@app.route("/leitores")
@login_required
def leitores():
    busca = request.args.get("q", "").strip()
    return render_template(
        "leitores/lista.html", leitores=banco.listar_leitores(busca), busca=busca
    )


def validar_leitor(form):
    """Valida o formulário de leitor. Devolve (valores digitados, dados prontos, erros)."""
    valores = {campo: form.get(campo, "").strip() for campo in ("nome", "email", "telefone")}
    erros = {}

    if not valores["nome"]:
        erros["nome"] = "Informe o nome."
    if not valores["email"]:
        erros["email"] = "Informe o e-mail."
    elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", valores["email"]):
        erros["email"] = "Informe um e-mail válido, como nome@exemplo.com."

    dados = {
        "nome": valores["nome"],
        "email": valores["email"].lower(),  # e-mail repetido é repetido em qualquer caixa
        "telefone": valores["telefone"] or None,
    }
    return valores, dados, erros


def mostrar_formulario_leitor(titulo_pagina, valores, erros=None):
    if erros:
        flash("Corrija os campos destacados.", "erro")
    return render_template(
        "leitores/form.html",
        titulo_pagina=titulo_pagina,
        valores=valores,
        erros=erros or {},
    )


MENSAGEM_EMAIL_REPETIDO = "Já existe um leitor com este e-mail."


@app.route("/leitores/novo", methods=["GET", "POST"])
@login_required
def novo_leitor():
    if request.method == "GET":
        return mostrar_formulario_leitor(
            "Novo leitor", {"nome": "", "email": "", "telefone": ""}
        )

    valores, dados, erros = validar_leitor(request.form)
    if not erros:
        try:
            banco.criar_leitor(dados["nome"], dados["email"], dados["telefone"])
        except banco.EmailJaCadastrado:
            erros["email"] = MENSAGEM_EMAIL_REPETIDO
    if erros:
        return mostrar_formulario_leitor("Novo leitor", valores, erros)

    flash(f"Leitor “{dados['nome']}” cadastrado.", "sucesso")
    return redirect(url_for("leitores"))


@app.route("/leitores/<int:leitor_id>/editar", methods=["GET", "POST"])
@login_required
def editar_leitor(leitor_id):
    leitor = banco.obter_leitor(leitor_id)
    if leitor is None:
        abort(404)
    titulo_pagina = "Editar leitor"

    if request.method == "GET":
        valores = {
            "nome": leitor["nome"],
            "email": leitor["email"],
            "telefone": leitor["telefone"] or "",
        }
        return mostrar_formulario_leitor(titulo_pagina, valores)

    valores, dados, erros = validar_leitor(request.form)
    if not erros:
        try:
            banco.atualizar_leitor(leitor_id, dados["nome"], dados["email"], dados["telefone"])
        except banco.EmailJaCadastrado:
            erros["email"] = MENSAGEM_EMAIL_REPETIDO
    if erros:
        return mostrar_formulario_leitor(titulo_pagina, valores, erros)

    flash(f"Leitor “{dados['nome']}” atualizado.", "sucesso")
    return redirect(url_for("leitores"))


@app.route("/leitores/<int:leitor_id>/excluir", methods=["GET", "POST"])
@login_required
def excluir_leitor(leitor_id):
    leitor = banco.obter_leitor(leitor_id)
    if leitor is None:
        abort(404)

    if request.method == "POST":
        # A trava mora no DELETE do banco: se houver empréstimo, nada é apagado.
        if banco.excluir_leitor(leitor_id):
            flash(f"Leitor “{leitor['nome']}” excluído.", "erro")
            return redirect(url_for("leitores"))
        flash("Não foi possível excluir: este leitor tem empréstimos no histórico.", "erro")
        status = 409
    else:
        status = 200

    emprestimos = banco.contar_emprestimos_do_leitor(leitor_id)
    return render_template(
        "leitores/excluir.html", leitor=leitor, emprestimos=emprestimos
    ), status


@app.errorhandler(404)
def pagina_nao_encontrada(erro):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(debug=True)
