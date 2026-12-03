# Estante — sistema de uma biblioteca comunitária

Projeto Flask feito em entregas, com uma pessoa iniciante. Plano das 11 entregas:
1 fundação e visual · 2 listar e buscar livros · 3 cadastrar e editar livro · 4 excluir livro ·
5 leitores · 6 lista de empréstimos · 7 emprestar · 8 devolver · 9 painel · 10 login · 11 auditoria.

## Regras

- Stack fixa: Flask + Jinja + sqlite3. Sem ORM, JavaScript, framework de CSS ou biblioteca nova.
- Todo SQL fica em `banco.py`, sempre com placeholder `?`.
- Tela nova usa só as classes do `style.css`: nada de style inline nem cor fora do `:root`.
- Uma entrega por prompt; não refatore o que já funciona.
- Depois da fundação, não execute scripts que alterem o `estante.db`. Os testes no navegador são do usuário.
- Ao terminar cada entrega: confira a sintaxe, explique o diff por arquivo e pare.

## Regras de negócio

- Prazo de 14 dias; só empresta livro com exemplar disponível; no máximo 3 empréstimos ativos por leitor.
- Devolver devolve o exemplar. Atrasado = sem devolução e com data prevista anterior a hoje.

## Convenções

- Interface e mensagens em português do Brasil. Categorias de flash: `sucesso` e `erro`.
- Python do projeto: `.venv\Scripts\python.exe`. Testes: `.venv\Scripts\python.exe -m unittest discover` (usam banco temporário, nunca o `estante.db`).
