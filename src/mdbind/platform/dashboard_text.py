"""Words and formatted text of the dashboard (B-070).

- :class:`Language`: the sentences of the interface, in English and Portuguese.
  The words of a method come from its adapter.
- :class:`Markdown`: the text of a memory as HTML. That text is hostile by
  default: no raw HTML, no image, and only links to web pages or to the memory.
"""

from __future__ import annotations

import posixpath
import re
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import quote, unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token
from markupsafe import Markup, escape

LANGUAGES = ("en", "pt-BR")

_MONTHS = {
    "en": "January February March April May June July August September October November December".split(),
    "pt-BR": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split(),
}

# key: (English, Portuguese); a pair holds the forms for one and for more
_WORDS: dict[str, tuple[Any, Any]] = {
    "projects": ("Projects", "Projetos"),
    "backup_old": ("The last backup of this server was made", "A última cópia de segurança deste servidor foi feita"),
    "backup_none": ("This server has no backup.", "Este servidor não tem cópia de segurança."),
    "backup_tell": ("If you do not take care of the server, tell the person who does.",
                    "Se não é você quem cuida do servidor, avise essa pessoa."),
    "projects_n": (("{n} project", "{n} projects"), ("{n} projeto", "{n} projetos")),
    "projects_recent": ("{recent} changed in the last 2 days.", "{recent} com mudanças nos últimos 2 dias."),
    "no_projects": ("No project yet", "Nenhum projeto ainda"),
    "no_projects_help": (
        "Ask your agent to create one in this server. It appears here by itself.",
        "Peça ao seu agente para criar um neste servidor. Ele aparece aqui sozinho."),
    "constitution": ("Constitution", "Constituição"),
    "constitution_lead": ("The rules of this project, in full.", "As regras deste projeto, no texto completo."),
    "constitution_laws": (
        ("The rules of this project, in full. {n} law completes them.", "The rules of this project, in full. {n} laws complete them."),
        ("As regras deste projeto, no texto completo. {n} lei as completa.", "As regras deste projeto, no texto completo. {n} leis as completam.")),
    "laws": ("Laws", "Leis"),
    "law_lead": ("A law of this project, below its constitution.", "Uma lei deste projeto, abaixo da constituição."),
    "constitution_none": ("This project has no constitution yet", "Este projeto ainda não tem constituição"),
    "constitution_help": (
        "It is the file CONSTITUTION.md at the root of the memory. Ask your agent to write it with you.",
        "É o arquivo CONSTITUTION.md na raiz da memória. Peça ao seu agente para escrever com você."),
    "contents": ("Contents", "Índice"),
    "documents": ("Documents", "Documentos"),
    "documents_lead": ("The full texts, as they are in the memory.", "Os textos completos, como estão na memória."),
    "documents_none": ("This memory has no documents yet.", "Esta memória ainda não tem documentos."),
    "no_adapter": ("This project does not say yet how to be shown", "Este projeto ainda não diz como quer ser mostrado"),
    "no_adapter_lead": ("For now, only its documents appear.", "Por enquanto, aparecem só os documentos dele."),
    "no_adapter_title": ("How to get its own pages", "Como ter páginas próprias"),
    "no_adapter_help": (
        "The pages come from the template of the project; Scrum and Kanban have them. A memory kept in a Git repository gets them when it is imported with a template: ask who takes care of this server.",
        "As páginas vêm do modelo do projeto; Scrum e Kanban têm as suas. Uma memória guardada em um repositório Git as recebe quando é importada com um modelo: peça a quem cuida deste servidor."),
    "bad_adapter": ("The adapter of this project has a problem", "O adaptador deste projeto tem um problema"),
    "bad_page": ("This page could not be made", "Não foi possível montar esta página"),
    "bad_page_lead": (
        "The adapter of the project has a problem here. The other pages work.",
        "O adaptador do projeto tem um problema aqui. As outras páginas funcionam."),
    "not_found": ("This page does not exist", "Esta página não existe"),
    "not_found_lead": (
        "The address may be wrong, or the record left the memory.",
        "O endereço pode estar errado, ou o registro saiu da memória."),
    "failed": ("Something went wrong here", "Algo deu errado aqui"),
    "failed_lead": (
        "The project did not change. Try again; if it repeats, see the log of the server.",
        "O projeto não mudou. Tente de novo; se repetir, veja o registro do servidor."),
    "back": ("See the projects", "Ver os projetos"),
    "skip": ("Skip to content", "Ir para o conteúdo"),
    "pages": ("Project pages", "Páginas do projeto"),
    "changed": ("Changed", "Mudou"),
    "updated": ("Updated", "Atualizado"),
    "data_from": ("Data read at", "Dados lidos em"),
    "read_only": ("For following only: nothing here changes the project.", "Só para acompanhar: nada aqui muda o projeto."),
    "refreshed": ("The page was updated with new data.", "A página foi atualizada com dados novos."),
    "nothing": ("Nothing to show here yet.", "Ainda não há nada para mostrar aqui."),
    "today": ("today", "hoje"),
    "yesterday": ("yesterday", "ontem"),
    "tomorrow": ("tomorrow", "amanhã"),
    "now": ("just now", "agora há pouco"),
    "minutes_ago": (("{n} minute ago", "{n} minutes ago"), ("há {n} minuto", "há {n} minutos")),
    "hours_ago": (("{n} hour ago", "{n} hours ago"), ("há {n} hora", "há {n} horas")),
    "days_ago": (("{n} day ago", "{n} days ago"), ("há {n} dia", "há {n} dias")),
    "months_ago": (("{n} month ago", "{n} months ago"), ("há {n} mês", "há {n} meses")),
    "in_days": (("in {n} day", "in {n} days"), ("em {n} dia", "em {n} dias")),
    "days": (("{n} day", "{n} days"), ("{n} dia", "{n} dias")),
    "up_to_days": (("up to {n} day", "up to {n} days"), ("até {n} dia", "até {n} dias")),
    "less_day": ("less than a day", "menos de um dia"),
    "no_status": ("No status", "Sem status"),
    "unknown_status": ("Unknown status: {status}", "Status desconhecido: {status}"),
    "items": (("{n} item", "{n} items"), ("{n} item", "{n} itens")),
    "part": (("part", "parts"), ("parte", "partes")),
    # progress; verbs, so that they fit any noun
    "p_done": (("finished", "finished"), ("terminou", "terminaram")),
    "p_active": ("in progress", "em andamento"),
    "p_blocked": ("blocked", "com bloqueio"),
    "p_waiting": ("waiting", "à espera"),
    "p_dropped": ("dropped", "fora do plano"),
    "p_unknown": ("with no status", "sem status"),
    "of": ("{n} of {total}", "{n} de {total}"),
    "rows_done": ("{n} of {total} {what} finished", "{n} de {total} {what}"),
    # list
    "waits": ("Depends on", "Depende de"),
    "can_start": ("Can start: no open dependency", "Pode começar: nenhuma dependência aberta"),
    "waits_unknown": ("Status of the dependency not known: {ids}", "Dependência sem status conhecido: {ids}"),
    "no_value": ("not on record", "sem registro"),
    "more": (("Show {n} more", "Show {n} more"), ("Mostrar mais {n}", "Mostrar mais {n}")),
    # board
    "limit": ("Limit: {n}", "Limite: {n}"),
    "over_limit": ("Over the limit of {n}", "Passou do limite de {n}"),
    "over_title": (
        "Too much work at the same time in “{column}”: {n}, and the limit is {limit}",
        "Há trabalho demais ao mesmo tempo em “{column}”: {n}, e o limite é {limit}"),
    "over_lead": ("Finish one before starting another.", "Vale terminar um antes de começar outro."),
    "stale": (("No move for {n} day", "No move for {n} days"), ("Sem andar há {n} dia", "Sem andar há {n} dias")),
    "stale_lead": (
        ("{n} card has not moved for {days} days or more.", "{n} cards have not moved for {days} days or more."),
        ("{n} cartão não anda há {days} dias ou mais.", "{n} cartões não andam há {days} dias ou mais.")),
    "limits_unreadable": (
        "The limits of the columns could not be read from {file}.",
        "Não foi possível ler os limites das colunas em {file}."),
    "unplaced": ("Out of the columns", "Fora das colunas"),
    "latest": ("The {n} latest", "Os {n} mais recentes"),
    # changes
    "changes": ("What changed in the last {n} days", "O que mudou nos últimos {n} dias"),
    "no_changes": ("Nothing changed in the last {n} days.", "Nada mudou nos últimos {n} dias."),
    "by": ("by", "por"),
    "c_created": ("is new", "é novidade"),
    "c_created_as": ("is new, as “{status}”", "é novidade, em “{status}”"),
    "c_removed": ("left the memory", "saiu da memória"),
    "c_status": ("moved from “{old}” to “{new}”", "passou de “{old}” para “{new}”"),
    "c_field": ("{field}: from {old} to {new}", "{field}: de {old} para {new}"),
    "c_rows": ("advanced: {n} {what} finished", "avançou: {n} {what} a menos para fazer"),
    "c_text": ("had its text updated", "teve o texto atualizado"),
    "texts": (("And {n} text-only edit.", "And {n} text-only edits."), ("E mais {n} edição só de texto.", "E mais {n} edições só de texto.")),
    "showing": ("Showing {n} of {total}.", "Mostrando {n} de {total}."),
    # bars
    "week_of": ("Week of {date}", "Semana de {date}"),
    "this_week": ("This week, so far", "Esta semana, até agora"),
    "bars_none": ("No finished work with known dates yet.", "Ainda não há trabalho terminado com datas conhecidas."),
    "bars_none_weeks": ("Nothing was finished in these weeks.", "Nada foi terminado nestas semanas."),
    "bars_unknown": (
        ("{n} more is finished, but its dates are not known.", "{n} more are finished, but their dates are not known."),
        ("Mais {n} já terminou, mas sem datas conhecidas.", "Mais {n} já terminaram, mas sem datas conhecidas.")),
    # people
    "nobody": (("{n} open record has no owner.", "{n} open records have no owner."), ("{n} registro em aberto não tem responsável.", "{n} registros em aberto não têm responsável.")),
    "people_none": ("There is no open work now.", "Não há trabalho em aberto agora."),
    # deadline
    "d_left": (("{n} day left", "{n} days left"), ("Falta {n} dia", "Faltam {n} dias")),
    "d_today": ("The last day is today", "O último dia é hoje"),
    "d_late": (("It ended {n} day ago", "It ended {n} days ago"), ("O prazo passou há {n} dia", "O prazo passou há {n} dias")),
    "d_unknown": ("We cannot tell: there is no end date on record.", "Não dá para dizer: não há data de fim registrada."),
    "d_started": ("Started", "Começo:"),
    "d_past": (
        ("The last finished one took {max}.", "Of the last {n} finished, half took {mid}; the longest took {max}."),
        ("O último a terminar levou {max}.", "Dos últimos {n} que terminaram, metade levou {mid}; o mais longo levou {max}.")),
    # item
    "summary": ("Summary", "Resumo"),
    "full_text": ("Full text", "Texto completo"),
    "full_record": ("Read the full record", "Ler o registro completo"),
    # what points here
    "points": ("What points here", "Quem aponta para cá"),
    "points_none": ("Nothing points here yet.", "Nada aponta para cá ainda."),
    "points_field": ("In its field “{field}”", "No campo “{field}”"),
    "points_link": ("Has a link to here", "Tem um link para cá"),
    "points_text": ("In the text: {text}", "No texto: {text}"),
    "points_lists": ("Also in the lists:", "Também aparece nas listas:"),
    "points_more": ("Load {n} more, of {left}", "Carregar mais {n}, de {left}"),
    "points_cut": ("Showing {n} of {total}. Choose a type to see the others.", "Mostrando {n} de {total}. Escolha um tipo para ver os outros."),
    "document": ("Document", "Documento"),
    "all": ("All", "Tudo"),
    "kind_backlog-item": ("Items", "Itens"),
    "kind_item": ("Items", "Itens"),
    "kind_sprint": ("Sprints", "Sprints"),
    "kind_card": ("Cards", "Cartões"),
    "kind_decision": ("Decisions", "Decisões"),
    "kind_decisions": ("Decisions", "Decisões"),
    "kind_lesson": ("Lessons", "Lições"),
    "kind_lessons": ("Lessons", "Lições"),
    "n_backlog-item": (("{n} item", "{n} items"), ("{n} item", "{n} itens")),
    "n_sprint": (("{n} sprint", "{n} sprints"), ("{n} sprint", "{n} sprints")),
    "n_card": (("{n} card", "{n} cards"), ("{n} cartão", "{n} cartões")),
    "and": ("and", "e"),
    # overview
    "overview": ("Overview", "Visão geral"),
    "overview_title": (("{n} of {what} finished", "{n} of {what} finished"), ("{n} de {what} já terminou", "{n} de {what} já terminaram")),
    "overview_none": ("No work on record yet", "Ainda não há trabalho registrado"),
    "overview_none_lead": ("The numbers of the project appear here with its first records.",
                           "Os números do projeto aparecem aqui com os primeiros registros."),
    "can_start_n": (("{n} can start now", "{n} can start now"), ("{n} já pode começar", "{n} já podem começar")),
    "held_n": (("{n} waits for others", "{n} wait for others"), ("{n} espera por outros", "{n} esperam por outros")),
    "dropped_n": (("{n} left the plan.", "{n} left the plan."), ("{n} saiu do plano.", "{n} saíram do plano.")),
    "by_month": ("Created and finished by month", "Criados e concluídos por mês"),
    "created_word": ("Created", "Criados"),
    "month_said": ("{month}: {created} created, {finished} finished", "{month}: {created} criados, {finished} concluídos"),
    "month_about": (("{n} is counted in the month of its sprint, because the history does not tell the day.",
                     "{n} are counted in the month of their sprint, because the history does not tell the day."),
                    ("{n} conta no mês da sprint, porque o histórico não diz o dia.",
                     "{n} contam no mês da sprint, porque o histórico não diz o dia.")),
    "month_undated": (("{n} finished on a day not known, and is out of the chart.", "{n} finished on days not known, and are out of the chart."),
                      ("{n} terminou em dia não conhecido e fica fora do gráfico.", "{n} terminaram em dias não conhecidos e ficam fora do gráfico.")),
    "month_older": ("Only the last {n} months appear.", "Aparecem só os últimos {n} meses."),
    "month_none": ("There are no known dates yet.", "Ainda não há datas conhecidas."),
    "missing": ("What is missing, by {names}", "O que falta, por {names}"),
    "missing_help": ("Choose a number to see the records.", "Escolha um número para ver os registros."),
    "missing_none": ("Nothing is missing.", "Não falta nada."),
    "missing_values": (("{n} more has no such values on record.", "{n} more have no such values on record."),
                       ("Mais {n} não tem esses valores anotados.", "Mais {n} não têm esses valores anotados.")),
    "holding": ("What unlocks more work", "O que destrava mais trabalho"),
    "holding_help": ("Unfinished work that others depend on.", "Trabalho não terminado do qual outros dependem."),
    "holding_none": ("No work waits for another.", "Nenhum trabalho espera por outro."),
    "holds_n": (("unlocks {n}", "unlocks {n}"), ("destrava {n}", "destrava {n}")),
    "ready": ("Ready to start", "Prontos para começar"),
    "ready_none": ("Nothing can start now.", "Nada pode começar agora."),
    "central": ("Central records", "Registros centrais"),
    "central_help": ("The most cited ones. A change in them reaches more parts of the project. General lists do not count.",
                     "Os mais citados. Uma mudança neles alcança mais partes do projeto. As listas gerais não contam."),
    "central_none": ("Nothing cites another record yet.", "Nenhum registro cita outro ainda."),
    # map of the files
    "map": ("Map", "Mapa"),
    "map_title": ("How the files are linked", "Como os arquivos se ligam"),
    "map_lead": ("The larger the point, the more files point to it. Choose one to see what is around it.",
                 "Quanto maior o ponto, mais arquivos apontam para ele. Escolha um para ver a vizinhança."),
    "map_find": ("Find a file", "Encontrar um arquivo"),
    "map_label": ("Map of the files. The lists on this page have the same links. Arrow keys move, plus and minus zoom, zero shows everything.",
                  "Mapa dos arquivos. As listas desta página trazem as mesmas ligações. As setas movem, mais e menos aproximam e afastam, e zero mostra tudo."),
    "map_filters": ("What appears in the map", "O que aparece no mapa"),
    "map_texts": ("Citations in the text", "Citações no texto"),
    "map_lists": ("General lists", "Listas gerais"),
    "map_closer": ("Zoom in", "Aproximar"),
    "map_farther": ("Zoom out", "Afastar"),
    "map_whole": ("See everything", "Ver tudo"),
    "map_part": ("Showing {n} of {total} files: the most cited ones. Search for a file to see what is around it.",
                 "Mostrando {n} de {total} arquivos: os mais citados. Procure um arquivo para ver a vizinhança dele."),
    "map_part_at": ("Showing {n} of {total} files: the ones closest to what you chose.",
                    "Mostrando {n} de {total} arquivos: os mais próximos do que você escolheu."),
    "map_part_all": ("See the most cited ones", "Ver os mais citados"),
    "map_lines": (("{n} weaker link did not fit in the drawing.", "{n} weaker links did not fit in the drawing."),
                  ("{n} ligação mais fraca não coube no desenho.", "{n} ligações mais fracas não couberam no desenho.")),
    "map_in_view": ("Files in view", "Arquivos à vista"),
    "map_in_view_help": ("From the most cited to the least cited.", "Do mais citado para o menos citado."),
    "map_to": ("Point here", "Apontam para cá"),
    "map_of": ("Points to", "Aponta para"),
    "map_open": ("Open the page", "Abrir a página"),
    "map_clear": ("Clear the choice", "Limpar a escolha"),
    "map_around": ("Bring everything around it", "Trazer toda a vizinhança"),
    "map_more": ("Load {n} more, of {left}", "Carregar mais {n}, de {left}"),
    "map_none": ("None.", "Nenhum."),
    "map_tip": ("{title} ({status}, cited by {n})", "{title} ({status}, citado por {n})"),
    "map_matches": ("Found", "Encontrados"),
    "map_hidden": ("Nothing in view. Turn on some of the filters.", "Nada à vista. Ligue algum dos filtros."),
    "map_wrong": ("No file with “{search}”. Try a part of the title or an ID.", "Nenhum arquivo com “{search}”. Tente uma parte do título ou um ID."),
    "map_links": ("See its links", "Ver as ligações"),
    "map_see": ("See in the map", "Ver no mapa"),
    # finished
    "finished": ("Finished", "Concluídos"),
    "finished_title": (("{what} finished", "{what} finished"), ("{what} já terminou", "{what} já terminaram")),
    "finished_lead": ("From the newest to the oldest. What left the plan is here too.",
                      "Do mais recente para o mais antigo. O que saiu do plano também fica aqui."),
    "finished_none": ("Nothing finished yet", "Nada terminou ainda"),
    "finished_none_lead": ("What ends appears here by itself.", "O que terminar aparece aqui sozinho."),
    "search": ("Search", "Buscar"),
    "search_hint": ("Title or ID", "Título ou ID"),
    "show": ("Show", "Mostrar"),
    "dropped_kind": ("{kind} out of the plan", "{kind} fora do plano"),
    "period": ("Period", "Período"),
    "period_all": ("The whole project", "Todo o projeto"),
    "apply": ("Search", "Buscar"),
    "found": (("{n} found", "{n} found"), ("{n} encontrado", "{n} encontrados")),
    "found_none": ("Nothing found. Try another word or period.", "Nada encontrado. Tente outra palavra ou outro período."),
    "found_undated": (("{n} more has no known day, and appears only in the whole project.", "{n} more have no known day, and appear only in the whole project."),
                      ("Mais {n} não tem dia conhecido e só aparece em todo o projeto.", "Mais {n} não têm dia conhecido e só aparecem em todo o projeto.")),
    "about_day": ("about {date}", "por volta de {date}"),
    "about_help": ("“About” is the date of the sprint or group: the history does not tell the exact day.",
                   "“Por volta de” é a data da sprint ou do grupo: o histórico não diz o dia exato."),
    "day_unknown": ("day not known", "dia não conhecido"),
    "done_in": ("Done in", "Feito em"),
    "history": ("What happened to it", "O que aconteceu"),
    "path": ("Time in each status", "Tempo em cada status"),
    "since": ("Since", "Desde"),
    "so_far": ("so far", "até agora"),
    "metadata_missing": (
        "This record has no metadata, so its status is not known. See the text.",
        "Este registro não tem metadados, por isso o status não é conhecido. Veja o texto."),
    "metadata_invalid": (
        "The metadata of this record could not be read. See the text.",
        "Não foi possível ler os metadados deste registro. Veja o texto."),
    "truncated": (
        "The history of this project is long: only the latest part was read.",
        "O histórico deste projeto é longo: só a parte mais recente foi lida."),
    "work": ("Work", "Trabalho"),
    "long_text": ("This text is very long, so it is shown without formatting.", "Este texto é muito longo, por isso aparece sem formatação."),
    # sign-in
    "signin": ("Sign in to see the projects", "Entre para ver os projetos"),
    "signin_lead": ("The dashboard only shows. Nothing here changes a project.", "O painel só mostra. Nada aqui muda um projeto."),
    "signin_account": ("Sign in with my account", "Entrar com a minha conta"),
    "signin_or": ("Or use an access token, if you were given one:", "Ou use um token de acesso, se recebeu um:"),
    "signin_only": ("Use the access token that you were given.", "Use o token de acesso que você recebeu."),
    "token": ("Access token", "Token de acesso"),
    "signin_token": ("Sign in with the token", "Entrar com o token"),
    "signout": ("Sign out", "Sair"),
    "signed_out": (
        "You left the dashboard. Your account may still be open at the sign-in provider.",
        "Você saiu do painel. A sua conta pode continuar aberta no provedor de acesso."),
    "e_token": ("This token is not valid, or was revoked.", "Este token não é válido ou foi revogado."),
    "e_again": ("The sign-in did not finish, or took too long. Try again.", "A entrada não terminou ou demorou demais. Tente de novo."),
    "e_other_site": ("The request came from another site. Try again from this page.", "O pedido veio de outro site. Tente de novo por esta página."),
    "e_unavailable": ("The sign-in provider does not answer. Try again in a moment.", "O provedor de acesso não responde. Tente de novo daqui a pouco."),
    "e_not_member": (
        "Your account is not in the member list. Ask the administrator of this server to add your email.",
        "A sua conta não está na lista de membros. Peça a quem administra este servidor para incluir o seu e-mail."),
    "e_not_verified": (
        "The email of your account is not verified. Verify it at the sign-in provider and come back.",
        "O e-mail da sua conta não está verificado. Verifique no provedor de acesso e volte."),
    "e_no_email": (
        "The sign-in provider did not tell the email of your account.",
        "O provedor de acesso não informou o e-mail da sua conta."),
    "e_other_account": (
        "The member with this email entered before with another account. Ask the administrator of this server to add it again.",
        "O membro com este e-mail já entrou com outra conta. Peça a quem administra este servidor para refazer o cadastro."),
    "image": ("image: {alt}", "imagem: {alt}"),
}


class Language:
    """Sentences, dates, and numbers in one language."""

    def __init__(self, code: str, now: datetime, user: str | None = None) -> None:
        self.code = code
        self.user = user  # who reads, when there is a sign-in
        self.now = now
        self._index = LANGUAGES.index(code)

    @staticmethod
    def knows(key: str) -> bool:
        return key in _WORDS

    @property
    def other(self) -> tuple[str, str]:
        return ("pt-BR", "Português") if self.code == "en" else ("en", "English")

    def __call__(self, key: str, n: int | None = None, **values: Any) -> str:
        text = _WORDS[key][self._index]
        if isinstance(text, tuple):
            text = text[0 if n == 1 else 1]
        return text.format(n=n, **values) if n is not None or values else text

    def join(self, parts: Iterable[Any]) -> str:
        *first, last = [str(p) for p in parts]
        return f"{', '.join(first)} {self('and')} {last}" if first else last

    def short_month(self, value: date) -> str:
        return _MONTHS[self.code][value.month - 1][:3]

    def month(self, value: date) -> str:
        name = _MONTHS[self.code][value.month - 1]
        return f"{name} {value.year}" if self.code == "en" else f"{name[0].upper()}{name[1:]} de {value.year}"

    def date(self, value: date) -> str:
        month = _MONTHS[self.code][value.month - 1]
        return f"{month} {value.day}, {value.year}" if self.code == "en" else f"{value.day} de {month} de {value.year}"

    def short_date(self, value: date) -> str:
        month = _MONTHS[self.code][value.month - 1][:3]
        return f"{month} {value.day}" if self.code == "en" else f"{value.day} de {month}"

    def _day(self, value: date) -> str:
        days = (self.now.date() - value).days
        if days in (0, 1, -1):
            return self({0: "today", 1: "yesterday", -1: "tomorrow"}[days])
        if days < 0:
            return self("in_days", -days) if days > -45 else self.date(value)
        return self("days_ago", days) if days < 45 else self("months_ago", round(days / 30)) if days < 700 else self.date(value)

    def ago(self, value: date | int | None) -> Markup:
        """A relative time, with the exact one on hover. A number is a moment; a date has no hour."""

        if value is None:
            return Markup("")
        if isinstance(value, date):
            return Markup('<time datetime="{}" title="{}">{}</time>').format(value.isoformat(), self.date(value), self._day(value))
        try:
            moment = datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, ValueError, OSError):
            return Markup("")
        minutes = int((self.now - moment).total_seconds() // 60)
        if minutes < 2:
            text = self("now") if minutes > -5 else self._day(moment.date())
        elif minutes < 60:
            text = self("minutes_ago", minutes)
        elif minutes < 24 * 60:
            text = self("hours_ago", minutes // 60)
        else:
            text = self._day(moment.date())
        return Markup('<time datetime="{}" title="{}">{}</time>').format(moment.isoformat(), self.moment(moment), text)

    def moment(self, value: datetime) -> str:
        return f"{self.date(value.date())}, {value:%H:%M} UTC"

    def duration(self, days: int) -> str:
        return self("days", days) if days else self("less_day")

    def up_to(self, days: int) -> str:
        return self("up_to_days", days) if days else self("less_day")


def choose_language(cookie: str | None, accept: str | None) -> str:
    if cookie in LANGUAGES:
        return cookie
    best, weight = "en", 0.0
    for part in (accept or "")[:500].split(","):
        name, _, quality = part.strip().partition(";q=")
        try:
            value = float(quality) if quality else 1.0
        except ValueError:
            continue
        found = "pt-BR" if name.lower().startswith("pt") else "en" if name.lower().startswith("en") else None
        if found and value > weight:
            best, weight = found, value
    return best


_COMMON = {
    "pt-BR": frozenset("de que não para uma com os dos das em é por ao sem".split()),
    "en": frozenset("the and of to is in for with that not this are by from".split()),
}


def guess_language(text: str) -> str | None:
    """Language of a text of the memory, for screen readers and hyphens; ``None`` when unsure."""

    words = re.findall(r"[^\W\d_]+", text[:20_000].lower())
    score = {code: sum(w in common for w in words) for code, common in _COMMON.items()}
    best = max(score, key=score.get)
    other = min(score.values())
    return best if score[best] >= 3 and score[best] > 2 * other else None


# -- Markdown --------------------------------------------------------------------------------------

_DIRECTIVE = re.compile(r"^@(?:ref|include)(?::\s*|$)")
_SECTION_LINE = re.compile(r"^section:\s*(\S.*?)\s*$", re.M)
_CHECK = re.compile(r"^\[([ xX])\] ")
_FACT = re.compile(r"^[A-ZÀ-Ý][\w ]{0,40}: \S")
_SAFE_ID = re.compile(r"[^\w.-]+")

LinkTarget = Callable[[str], "str | None"]


def anchor(section: str) -> str:
    return "s-" + _SAFE_ID.sub("-", section)[:200]


# Formatting takes seconds for a text made to be slow, and every reader of the server waits.
# The longest file of this project has 30,000 characters.
MAX_FORMATTED = 100_000


class Markdown:
    """Renders the text of one file. ``page_of`` gives the address of a file of the memory, or ``None``."""

    def __init__(self, page_of: LinkTarget, language: Language) -> None:
        self._page_of = page_of
        self._language = language
        self._md = MarkdownIt("commonmark", {"html": False, "maxNesting": 30}).enable(["table", "strikethrough"])
        self._md.renderer.rules["image"] = self._image  # not add_render_rule, which would bind it again
        self._md.add_render_rule("table_open", lambda *_: '<div class="scroll" tabindex="0"><table>')
        self._md.add_render_rule("table_close", lambda *_: "</table></div>")

    def _image(self, tokens, index, options, env) -> str:
        """Images are not loaded: they would tell another site who reads this page."""

        return f'<span class="s">[{escape(self._language("image", alt=tokens[index].content or "?"))}]</span>'

    # -- links ---------------------------------------------------------------------------------

    def _href(self, href: str, path: str) -> tuple[str | None, bool]:
        """Address for a link of the file ``path``, and whether it leaves the dashboard."""

        try:
            parts = urlsplit(href)
        except ValueError:
            return None, False
        if parts.scheme in ("http", "https") and parts.netloc:
            return href, True
        if parts.scheme or parts.netloc or href.startswith(("/", "\\")):
            return None, False
        target = path
        if parts.path:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(parts.path)))
        page = self._page_of(target)
        if page is None:
            return None, False
        return page + (f"#{quote(anchor(unquote(parts.fragment)))}" if parts.fragment else ""), False

    def _inline(self, children: list[Token], path: str, links: bool) -> list[Token]:
        out: list[Token] = []
        opened: list[bool] = []
        for index, token in enumerate(children):
            if token.type == "link_open":
                href, external = self._href(str(token.attrGet("href") or ""), path)
                keep = links and href is not None
                opened.append(keep)
                following = children[index + 1] if index + 1 < len(children) else None
                if following is not None and following.type == "text":
                    label = _DIRECTIVE.sub("", following.content)
                    following.content = label or posixpath.basename(str(token.attrGet("href") or "").split("#")[0])
                if keep:
                    token.attrs = {"href": href}
                    if external:
                        token.attrs["rel"] = "noopener noreferrer nofollow"
                    out.append(token)
            elif token.type == "link_close":
                if opened and opened.pop():
                    out.append(token)
            else:
                out.append(token)
        return out

    def inline(self, text: Any) -> Markup:
        """One line of text, such as a title, with no links."""

        flat = " ".join(str(text).split())[:1000]
        tokens = self._md.parseInline(flat)
        for token in tokens:
            token.children = self._inline(token.children or [], "", links=False)
        return Markup(self._md.renderer.render(tokens, self._md.options, {}))

    def plain(self, text: Any) -> str:
        return " ".join(Markup(self.inline(text)).striptags().split())

    # -- whole texts ---------------------------------------------------------------------------

    def render(self, text: str, path: str, *, title: bool = False, law: bool = False) -> tuple[Markup, list[tuple[str, str]]]:
        """HTML of a file, and its parts ``(anchor, title)``. A very long one is shown whole, as plain text.

        The metadata blocks that follow a heading are not printed: they are for programs. Without
        ``title``, the first heading is left out, because the page already shows it.
        """

        if len(text) > MAX_FORMATTED:
            return Markup('<p class="s">{}</p><pre class="long">{}</pre>').format(self._language("long_text"), text), []
        tokens = self._md.parse(text)
        out: list[Token] = []
        parts: list[tuple[str, str]] = []
        heading: Token | None = None  # the last heading, when nothing else came after it
        used: set[str] = set()
        skip_title = not title
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token.type == "heading_open":
                content = tokens[index + 1]
                if token.tag == "h1" and skip_title:
                    skip_title = False
                    heading = Token("heading_open", "h1", 1)
                    index += 3
                    continue
                skip_title = False
                heading = token
                if not law and token.tag == "h1":
                    token.tag = tokens[index + 2].tag = "h2"
                name = anchor(f"{len(parts) + 1}")
                if token.tag == "h2":
                    parts.append((name, self.plain(content.content)))
                    token.attrs = {"id": name}
                self._finish(content, path)
                out += tokens[index:index + 3]
                index += 3
                continue
            if token.type == "fence" and heading is not None and token.info.strip() == "yaml":
                section = _SECTION_LINE.search(token.content)
                if section:
                    name = anchor(section.group(1).strip("\"'"))
                    if name not in used:  # links to the section arrive at its heading
                        used.add(name)
                        old = heading.attrs.get("id")
                        heading.attrs = {"id": name}
                        parts = [(name if a == old else a, t) for a, t in parts]
                    heading = None
                    index += 1
                    continue
            heading = None
            if token.type == "inline":
                self._finish(token, path)
                self._decorate(out, token, law)
            out.append(token)
            index += 1
        html = self._md.renderer.render(out, self._md.options, {})
        return Markup(html), parts

    def _finish(self, token: Token, path: str) -> None:
        token.children = self._inline(token.children or [], path, links=True)

    def _decorate(self, before: list[Token], token: Token, law: bool) -> None:
        """Check marks of a list, and the lines of facts at the start of a constitution."""

        check = _CHECK.match(token.content)
        if check and len(before) >= 2 and before[-2].type == "list_item_open" and token.children:
            before[-2].attrs = {"class": "ck n" if check.group(1) == " " else "ck y"}
            token.children[0].content = token.children[0].content[4:]
        lines = token.content.split("\n")
        if law and len(lines) > 1 and before and before[-1].type == "paragraph_open" and all(map(_FACT.match, lines)):
            before[-1].attrs = {"class": "fm"}
            for child in token.children or []:
                if child.type == "softbreak":
                    child.type, child.tag = "hardbreak", "br"
