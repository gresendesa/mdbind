"""The constitution of a project: what a template asks for, and the text in articles (DEC-025).

A template does not bring rules. Its ``constitution.yaml`` says what must be defined
(placeholders), and the values come from the person. MdBind checks them, numbers the articles,
and writes the Markdown, so no value is ever read as a template.

The rules of the method are complementary laws (DEC-028). A template brings them written, in ``laws.yaml``;
the person may change them, and a title of the constitution lists them. Each law is a file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from pathlib import PurePosixPath
from typing import Any, Iterable, Mapping

import yaml

CONTRACT_VERSION = 1
LAWS_VERSION = 1
LAWS = "laws"  # the folder of the laws, beside the constitution, and what its title defines
MAX_LAWS = 20
MAX_CONTRACT = 100_000  # bytes
MAX_ARTICLES = 150
MAX_PARTS = 40  # items, or paragraphs, of one article
MAX_TEXT = 2_000
LANGUAGES = ("en", "pt_br")
LANGUAGE_NAMES = {"en": "English", "pt_br": "Português do Brasil"}

# What the person chooses in every constitution, with any template.
CHOICES: dict[str, dict[str, Any]] = {
    "origin": {
        "ask": {"en": "Where do the rules come from?", "pt_br": "De onde vêm as regras?"},
        "options": {
            "dogmatic": {"en": ("dogmatic", "made from zero, in this conversation"),
                         "pt_br": ("dogmática", "feita do zero, nesta conversa")},
            "historical": {"en": ("historical", "based on the constitution of a project whose practices are settled"),
                           "pt_br": ("histórica", "parte da constituição de um projeto cujas práticas já se firmaram")},
        },
    },
    "purpose": {
        "ask": {"en": "What is the text for?", "pt_br": "Para que serve o texto?"},
        "options": {
            "guarantee": {"en": ("guarantee", "sets limits to the power of agents and people"),
                          "pt_br": ("garantia", "impõe limites ao poder de agentes e pessoas")},
            "directive": {"en": ("directive", "sets goals that the project must reach"),
                          "pt_br": ("dirigente", "aponta metas que o projeto deve alcançar")},
            "balance": {"en": ("balance", "describes how the work is done today, to be reviewed at each stage"),
                        "pt_br": ("balanço", "retrata como se trabalha hoje, para ser revista a cada etapa")},
        },
    },
    "extension": {
        "ask": {"en": "How long should it be?", "pt_br": "Qual deve ser o tamanho?"},
        "options": {
            "synthetic": {"en": ("synthetic", "only the essential; good for small teams"),
                          "pt_br": ("sintética", "só o essencial; boa para equipes pequenas")},
            "analytic": {"en": ("analytic", "detailed; good when a mistake is expensive"),
                         "pt_br": ("analítica", "detalhada; boa quando um erro custa caro")},
        },
    },
    "stability": {
        "ask": {"en": "How hard should it be to change the rules?", "pt_br": "Quanto deve custar mudar as regras?"},
        "options": {
            "flexible": {"en": ("flexible", "changes like any other text of the project"),
                         "pt_br": ("flexível", "muda como qualquer outro texto do projeto")},
            "semi_rigid": {"en": ("semi-rigid", "some articles change easily, and others need a process"),
                           "pt_br": ("semirrígida", "alguns artigos mudam facilmente, e outros exigem um processo próprio")},
            "rigid": {"en": ("rigid", "every change needs a process, defined in the text"),
                      "pt_br": ("rígida", "toda mudança exige um processo próprio, definido no texto")},
            "super_rigid": {"en": ("super-rigid", "rigid, and some articles never change"),
                            "pt_br": ("super-rígida", "é rígida, e alguns artigos nunca mudam")},
            "immutable": {"en": ("immutable", "nothing changes, not even to correct a mistake"),
                          "pt_br": ("imutável", "nada muda, nem para corrigir um erro")},
        },
    },
}
# What the AI classifies by itself, with the permission of the person (DEC-025).
ANALYSIS: dict[str, dict[str, Any]] = {
    "practice": {
        "ask": {"en": "Does the practice follow the text?", "pt_br": "A prática segue o texto?"},
        "options": {
            "normative": {"en": ("normative", "the practice follows the text"), "pt_br": ("normativa", "a prática segue o texto")},
            "nominal": {"en": ("nominal", "the text is ahead of the practice"), "pt_br": ("nominal", "o texto está à frente da prática")},
            "semantic": {"en": ("semantic", "the text only confirms the power of who already has it"),
                         "pt_br": ("semântica", "o texto só confirma o poder de quem já o tem")},
        },
    },
    "ideology": {
        "ask": {"en": "Does it follow one idea or several?", "pt_br": "Segue uma só ideia ou várias?"},
        "options": {
            "orthodox": {"en": ("orthodox", "it follows one idea"), "pt_br": ("ortodoxa", "segue uma só ideia")},
            "eclectic": {"en": ("eclectic", "it combines different ideas"), "pt_br": ("eclética", "combina ideias diferentes")},
        },
    },
    "content": {
        "ask": {"en": "Are all the rules about the essential?", "pt_br": "Todas as regras tratam do essencial?"},
        "options": {
            "material": {"en": ("material", "the rules are about purpose, power, and limits"),
                         "pt_br": ("material", "as regras tratam de finalidade, poder e limites")},
            "formal": {"en": ("formal", "it also has rules that could be in another document"),
                       "pt_br": ("formal", "tem também regras que poderiam estar em outro documento")},
        },
    },
}
ANALYSIS_FILE = "constitution-analysis.md"

# How an article changes: like any text, through the process of the constitution, or never.
_CHANGE = {"flexible": "free", "semi_rigid": "process", "rigid": "process", "super_rigid": "process", "immutable": "never"}

CHANGES = "changes"  # the last title of every constitution: who approves a change, and how
_CHANGES_TITLE = {"en": "Of the changes", "pt_br": "Das mudanças"}
_CHANGES_DESCRIPTION = {
    "en": "Who approves a change in these rules, and what the change needs.",
    "pt_br": "Quem aprova uma mudança nestas regras e o que a mudança exige.",
}
_CHANGE_WORDS = {
    "en": {"free": "Changes freely.", "process": "Changes only through the process of this constitution.", "never": "Never changes."},
    "pt_br": {"free": "Muda livremente.", "process": "Só muda pelo processo desta constituição.", "never": "Nunca muda."},
}
_WORDS = {
    "en": {"heading": "Constitution", "grant": "{who}, constituent of this project, grants this constitution.",
           "manual": "How this memory works:", "title": "Title", "article": "Article {n}", "sole": "Sole paragraph.",
           "law": "Law {n}", "analysis": "Analysis made by the AI", "based_on": "Based on:",
           "and": "and", "undefined": "To be defined:", "that": "the constituent"},
    "pt_br": {"heading": "Constituição", "grant": "{who}, constituinte deste projeto, outorga esta constituição.",
              "manual": "Como esta memória funciona:", "title": "Título", "article": "Art. {n}", "sole": "Parágrafo único.",
              "law": "Lei nº {n}", "analysis": "Análise feita pela IA", "based_on": "Baseada em:",
              "and": "e", "undefined": "A definir:", "that": "a pessoa constituinte"},
}

_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]")
# Characters that nobody sees in the text that they approve, and that an agent still reads.
_HIDDEN = re.compile("[\u061c\u180e\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\ud800-\udfff\U000e0000-\U000e007f]")
# The metadata, in every form that the parser of MdBind reads: other fences, and spaces around the name.
_METADATA = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*yaml[ \t]*\n(.*?)^ {0,3}\1[`~]*[ \t]*$", re.M | re.S)
_BLOCK = re.compile(r"(#|<|>|\||=|\[[^\]]*\]:|~~~|:::|[-*+](\s|$)|[-*_](\s*[-*_]){2,}\s*$|\d+[.)](\s|$))")
_INSIDE = ("```", "[@", "{{", "{%", "{#", "<!--")


class ConstitutionError(ValueError):
    """A contract or the values are not valid; ``problems`` has all the reasons."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Placeholder:
    """One thing that the constitution must, or may, define."""

    id: str
    title: Mapping[str, str]
    description: Mapping[str, str]
    required: bool


@dataclass(frozen=True)
class Law:
    """One complementary law, as the template brings it."""

    id: str  # also the name of its file
    title: Mapping[str, str]
    about: Mapping[str, str]  # one line, for who decides whether to change it
    articles: Mapping[str, list[dict[str, Any]]]  # by language
    receives: tuple[str, ...] = ()  # old placeholders of the constitution whose answers now belong to this law
    language: bool = False  # the law with the rule about the official language; its metadata has the language too


@dataclass(frozen=True)
class Contract:
    """What a template asks for, and the laws that it brings."""

    target: str
    manual: str
    placeholders: tuple[Placeholder, ...]  # in the order of the text; the last one is ``changes``
    laws: tuple[Law, ...] = ()
    laws_title: Mapping[str, str] | None = None
    laws_article: Mapping[str, dict[str, Any]] | None = None  # by language; its items are the list of the laws

    def get(self, placeholder_id: str) -> Placeholder | None:
        return next((p for p in self.placeholders if p.id == placeholder_id), None)

    def law_of(self, placeholder_id: str) -> Law | None:
        """The law that has what this placeholder of an older template defined."""

        return next((w for w in self.laws if placeholder_id in w.receives), None)

    def law_path(self, law: Law) -> str:
        return (PurePosixPath(self.target).parent / LAWS / f"{law.id}.md").as_posix()


# -- the contract of a template --------------------------------------------------------------------


def _texts(value: Any, where: str, problems: list[str]) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != set(LANGUAGES):
        problems.append(f"{where} must have the languages {' and '.join(LANGUAGES)}")
        return dict.fromkeys(LANGUAGES, "")
    for lang, text in value.items():
        if problem := text_problem(text):
            problems.append(f"{where}.{lang} {problem}")
    return {lang: str(text) for lang, text in value.items()}


def _read_mapping(raw: bytes) -> dict[Any, Any]:
    if len(raw) > MAX_CONTRACT:
        raise ConstitutionError([f"the file has more than {MAX_CONTRACT} bytes"])
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError, ValueError) as exc:
        raise ConstitutionError([f"it is not YAML: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ConstitutionError(["it must be a YAML mapping"])
    return data


def load_contract(raw: bytes) -> Contract:
    """Read ``constitution.yaml``; raise :class:`ConstitutionError` with every problem found."""

    data = _read_mapping(raw)
    problems: list[str] = []
    if data.get("constitution_version") != CONTRACT_VERSION:
        problems.append(f"constitution_version must be {CONTRACT_VERSION}")
    if unknown := sorted(str(k) for k in set(data) - {"constitution_version", "target", "manual", "placeholders"}):
        problems.append(f"unknown fields: {', '.join(unknown)}")
    target, manual = data.get("target"), data.get("manual")
    if not isinstance(target, str) or target.startswith("/") or ".." in target.split("/") or target.split("/")[-1] != "CONSTITUTION.md":
        problems.append("target must be the relative path of a CONSTITUTION.md")
    if not isinstance(manual, str) or not re.fullmatch(r"[\w./-]+\.md#[\w./-]+", manual) or ".." in manual:
        problems.append("manual must be the link to a section, such as mdb.md#manual")
    rows = data.get("placeholders")
    if not isinstance(rows, list) or not rows or len(rows) > 40:
        raise ConstitutionError([*problems, "placeholders must be a list with 1 to 40 entries"])
    found: list[Placeholder] = []
    for number, row in enumerate(rows, 1):
        name = row.get("id") if isinstance(row, dict) else None
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            problems.append(f"placeholder {number} needs an id with small letters, digits, and _")
            continue
        if unknown := sorted(str(k) for k in set(row) - {"id", "title", "description", "required"}):
            problems.append(f"{name} has unknown fields: {', '.join(unknown)}")
        if name == CHANGES or name in CHOICES or any(p.id == name for p in found):
            problems.append(f"the id {name} is repeated or belongs to MdBind")
        if not isinstance(row.get("required"), bool):
            problems.append(f"{name}.required must be true or false")
        found.append(Placeholder(
            name, _texts(row.get("title"), f"{name}.title", problems),
            _texts(row.get("description"), f"{name}.description", problems), row.get("required") is True))
    if problems:
        raise ConstitutionError(problems)
    found.append(Placeholder(CHANGES, _CHANGES_TITLE, _CHANGES_DESCRIPTION, True))
    return Contract(str(target), str(manual), tuple(found))


def load_laws(raw: bytes, contract: Contract) -> Contract:
    """Read ``laws.yaml``: the contract with the laws, or :class:`ConstitutionError` with every problem found."""

    data = _read_mapping(raw)
    problems: list[str] = []
    if data.get("laws_version") != LAWS_VERSION:
        problems.append(f"laws_version must be {LAWS_VERSION}")
    if unknown := sorted(str(k) for k in set(data) - {"laws_version", "title", "article", "laws"}):
        problems.append(f"unknown fields: {', '.join(unknown)}")
    if contract.get(LAWS):
        problems.append(f"the constitution cannot have a placeholder with the id {LAWS}: its title comes from the laws")
    title = _texts(data.get("title"), "title", problems)
    article = _both_languages("article", data.get("article"), problems)
    if any("items" in text for text in article.values()):
        problems.append("article must not have items: they are the list of the laws")
    rows = data.get("laws")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_LAWS:
        raise ConstitutionError([*problems, f"laws must be a list with 1 to {MAX_LAWS} entries"])
    found: list[Law] = []
    for number, row in enumerate(rows, 1):
        name = row.get("id") if isinstance(row, dict) else None
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            problems.append(f"law {number} needs an id with small letters, digits, and _")
            continue
        if unknown := sorted(str(k) for k in set(row) - {"id", "title", "about", "articles", "receives", "language"}):
            problems.append(f"{name} has unknown fields: {', '.join(unknown)}")
        if any(w.id == name for w in found):
            problems.append(f"the id {name} is repeated")
        if not isinstance(row.get("language", False), bool):
            problems.append(f"{name}.language must be true or false")
        elif row.get("language") and any(w.language for w in found):
            problems.append(f"{name}.language: another law already has the official language")
        receives = row.get("receives", [])
        if not isinstance(receives, list) or not all(isinstance(r, str) and _NAME.fullmatch(r) for r in receives):
            problems.append(f"{name}.receives must be a list of ids of placeholders")
            receives = []
        for old in receives:
            if contract.get(old) or any(old in w.receives for w in found):
                problems.append(f"{name}.receives has {old}, which belongs to the constitution or to another law")
        articles = row.get("articles")
        if not isinstance(articles, list) or not 1 <= len(articles) <= MAX_ARTICLES:
            problems.append(f"{name}.articles must be a list with 1 to {MAX_ARTICLES} articles")
            articles = []
        texts = [_both_languages(f"{name}[{n}]", a, problems) for n, a in enumerate(articles, 1)]
        found.append(Law(
            name, _texts(row.get("title"), f"{name}.title", problems), _texts(row.get("about"), f"{name}.about", problems),
            {lang: [text[lang] for text in texts if text] for lang in LANGUAGES}, tuple(receives), row.get("language") is True))
    if problems:
        raise ConstitutionError(problems)
    return replace(contract, laws=tuple(found), laws_title=title, laws_article=article)


def _both_languages(where: str, article: Any, problems: list[str]) -> dict[str, dict[str, Any]]:
    """One article in every language, with the same parts in each, so that a citation is right in any of them."""

    if not isinstance(article, dict) or set(article) != set(LANGUAGES):
        problems.append(f"{where} must have the languages {' and '.join(LANGUAGES)}")
        return {}
    wrong = [p for lang in LANGUAGES for p in _law_article_problems(f"{where}.{lang}", article[lang])]
    if not wrong and len({(len(a.get("items") or []), len(a.get("paragraphs") or [])) for a in article.values()}) > 1:
        wrong.append(f"{where} must have the same number of items and paragraphs in each language")
    problems += wrong
    return {} if wrong else dict(article)


def _law_article_problems(where: str, article: Any) -> list[str]:
    problems = _article_problems(where, article)
    if isinstance(article, dict) and article.get("change") not in (None, "process"):
        problems.append(f"{where} cannot have change '{article['change']}': a law always changes with an approval; "
                        "a rule of another kind belongs to the constitution")
    return problems


def describe(contract: Contract, lang: str) -> dict[str, Any]:
    """The contract for an agent: what to define, and what each choice means."""

    return {
        "choices": [
            {"id": name, "about": choice["ask"][lang],
             "options": [{"id": key, "name": text[lang][0], "meaning": text[lang][1]} for key, text in choice["options"].items()]}
            for name, choice in CHOICES.items()
        ],
        "placeholders": [
            {"id": p.id, "title": p.title[lang], "description": p.description[lang], "required": p.required}
            for p in contract.placeholders
        ],
        "analysis": [
            {"id": name, "about": part["ask"][lang],
             "options": [{"id": key, "name": text[lang][0], "meaning": text[lang][1]} for key, text in part["options"].items()]}
            for name, part in ANALYSIS.items()
        ],
        "laws": [
            {"id": w.id, "title": w.title[lang], "about": w.about[lang],
             "articles": [{k: v for k, v in article.items() if k != "change"} for article in w.articles[lang]]}
            for w in contract.laws
        ],
    }


# -- the values given by the person ----------------------------------------------------------------


def text_problem(text: Any) -> str | None:
    """Why this is not one line of plain text that Markdown and MdBind keep as text."""

    if not isinstance(text, str) or not text.strip():
        return "must be a text"
    if len(text) > MAX_TEXT:
        return f"has more than {MAX_TEXT} characters"
    if _CONTROL.search(text):
        return "must be one line, without control characters"
    if hidden(text):
        return "has characters that nobody can see"
    if _BLOCK.match(text.strip()):
        return "must not start with a Markdown mark, such as '#', '-' or '1.'"
    if mark := next((m for m in _INSIDE if m in text), None):
        return f"must not contain '{mark}'"
    return None


def hidden(text: str) -> bool:
    """Whether the text has characters that a person does not see when reading it."""

    return bool(_HIDDEN.search(text.removeprefix("\ufeff")))  # the mark at the start of a file is not text


def missing(contract: Contract, values: Mapping[str, Any]) -> list[str]:
    """What must still be defined, in order. The process of change counts with the stability."""

    choices = values.get("choices") or {}
    articles = values.get("articles") or {}
    left = [p.id for p in contract.placeholders if p.required and p.id != CHANGES and not articles.get(p.id)]
    left += [name for name in CHOICES if not choices.get(name) and name != "stability"]
    if not choices.get("stability") or not articles.get(CHANGES):
        left.append("stability")
    return left


def total(contract: Contract) -> int:
    """How many definitions a constitution of this contract needs."""

    return len(missing(contract, {}))


def check_values(contract: Contract, values: Any, *, draft: bool = False) -> list[str]:
    """Every problem of the values; with ``draft``, what is missing is not a problem."""

    if not isinstance(values, dict):
        return ["the values must be a mapping"]
    problems: list[str] = []
    allowed = {"constituent", "choices", "based_on", "articles", "immutable_confirmed"} | ({LAWS} if contract.laws else set())
    if unknown := sorted(str(k) for k in set(values) - allowed):
        problems.append(f"unknown fields: {', '.join(unknown)}")
    choices, articles = values.get("choices") or {}, values.get("articles") or {}
    if not isinstance(choices, dict) or not isinstance(articles, dict):
        return [*problems, "choices and articles must be mappings"]

    if (problem := text_problem(values.get("constituent"))) and not (draft and values.get("constituent") is None):
        problems.append(f"constituent {problem}")
    for name, chosen in choices.items():
        if name not in CHOICES:
            problems.append(f"unknown choice: {name}")
        elif chosen is not None and (not isinstance(chosen, str) or chosen not in CHOICES[name]["options"]):
            problems.append(f"{name} must be one of: {', '.join(CHOICES[name]['options'])}")
    if choices.get("origin") == "historical":
        if (problem := text_problem(values.get("based_on"))) and not (draft and values.get("based_on") is None):
            problems.append(f"based_on {problem}: say which project this constitution comes from")
    elif values.get("based_on") is not None:
        problems.append("based_on is only for the origin 'historical'")

    stability = choices.get("stability")
    ways: list[str] = []
    for name, rows in articles.items():
        if contract.get(name) is None and contract.law_of(name) is None:
            problems.append(f"unknown placeholder: {name}")
            continue
        if rows is None:
            continue
        if not isinstance(rows, list):
            problems.append(f"{name} must be a list of articles")
            continue
        for number, article in enumerate(rows, 1):
            where = f"{name}[{number}]"
            if contract.get(name) is None:
                problems += _law_article_problems(where, article)
                continue
            problems += _article_problems(where, article)
            if isinstance(article, dict):
                ways.append(str(article.get("change") or _CHANGE.get(str(stability), "process")))
    if len(ways) > MAX_ARTICLES:
        problems.append(f"there are more than {MAX_ARTICLES} articles")
    problems += _law_problems(contract, values.get(LAWS))
    if not problems:
        problems += [f"the law {w.id} would have more than {MAX_ARTICLES} articles" for w in contract.laws
                     if len(law_articles(contract, values, w, LANGUAGES[0])) > MAX_ARTICLES]
    if stability and not problems and not (draft and missing(contract, values)):
        problems += _stability_problems(stability, set(ways), values.get("immutable_confirmed") is True)
    if not draft and (left := missing(contract, values)):
        problems.append(f"still to be defined: {', '.join(left)}")
    return problems


def _law_problems(contract: Contract, given: Any) -> list[str]:
    if given is None or not contract.laws:
        return []
    if not isinstance(given, dict):
        return ["laws must be a mapping"]
    problems = []
    for name, rows in given.items():
        if not any(w.id == name for w in contract.laws):
            problems.append(f"unknown law: {name}; there are: {', '.join(w.id for w in contract.laws)}")
        elif rows is not None and (not isinstance(rows, list) or not rows):
            problems.append(f"laws.{name} must be the list of all its articles")
        else:
            problems += [p for n, article in enumerate(rows or [], 1) for p in _law_article_problems(f"laws.{name}[{n}]", article)]
    return problems


def law_articles(contract: Contract, values: Mapping[str, Any], law: Law, lang: str) -> list[dict[str, Any]]:
    """The articles of a law: those of the person, or of the template, and then the answers in the format of before the laws."""

    articles = values.get("articles") or {}
    rows = list((values.get(LAWS) or {}).get(law.id) or law.articles[lang])
    return rows + [article for old in law.receives for article in articles.get(old) or []]


def changed_laws(contract: Contract, values: Mapping[str, Any], lang: str) -> list[Law]:
    """The laws that are not as the template brings them."""

    return [w for w in contract.laws if law_articles(contract, values, w, lang) != w.articles[lang]]


def _article_problems(where: str, article: Any) -> list[str]:
    if not isinstance(article, dict):
        return [f"{where} must have a text"]
    problems = []
    if unknown := sorted(str(k) for k in set(article) - {"text", "items", "paragraphs", "change"}):
        problems.append(f"{where} has unknown fields: {', '.join(unknown)}")
    if problem := text_problem(article.get("text")):
        problems.append(f"{where}.text {problem}")
    for part in ("items", "paragraphs"):
        rows = article.get(part)
        if rows is None:
            continue
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_PARTS:
            problems.append(f"{where}.{part} must be a list with 1 to {MAX_PARTS} texts")
            continue
        for number, text in enumerate(rows, 1):
            if problem := text_problem(text):
                problems.append(f"{where}.{part}[{number}] {problem}")
    if article.get("change") not in (None, "free", "process", "never"):
        problems.append(f"{where}.change must be free, process, or never")
    return problems


def _stability_problems(stability: str, ways: set[str], confirmed: bool) -> list[str]:
    """The articles must agree with the stability that the person chose."""

    allowed = {"flexible": {"free"}, "semi_rigid": {"free", "process"}, "rigid": {"process"},
               "super_rigid": {"process", "never"}, "immutable": {"never"}}[stability]
    if ways - allowed:
        return [f"with the stability '{stability}', an article cannot have change '{sorted(ways - allowed)[0]}'"]
    if stability == "semi_rigid" and "free" not in ways:
        return ["semi_rigid needs at least one article with change 'free'"]
    if stability == "semi_rigid" and "process" not in ways:
        return ["semi_rigid needs at least one article with change 'process'"]
    if stability == "super_rigid" and "never" not in ways:
        return ["super_rigid needs at least one article with change 'never'"]
    if stability == "immutable" and not confirmed:
        return ["immutable needs immutable_confirmed: nothing can be corrected later, not even a typing error"]
    return []


# -- the text --------------------------------------------------------------------------------------


def _roman(number: int) -> str:
    text = ""
    for value, mark in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while number >= value:
            text, number = text + mark, number - value
    return text


def _ordinal(number: int, lang: str) -> str:
    return f"{number}º" if lang == "pt_br" and number < 10 else str(number)


def _block(fields: Mapping[str, Any]) -> str:
    return f"```yaml\n{yaml.safe_dump(dict(fields), sort_keys=False, allow_unicode=True, width=1000)}```"


def render(contract: Contract, values: Mapping[str, Any], *, project_name: str, lang: str, today: str,
           draft: bool = False, analysis: bool = False) -> str:
    """The complete constitution. With ``draft``, what is missing is marked as to be defined.

    ``analysis`` adds the link to the file of :func:`render_analysis`.
    """

    problems = check_values(contract, values, draft=draft)
    if problem := text_problem(project_name):
        problems.append(f"project_name {problem}")
    if problems:
        raise ConstitutionError(problems)
    words = _WORDS[lang]
    choices, articles = values.get("choices") or {}, values.get("articles") or {}
    left = missing(contract, values)
    who = (values.get("constituent") or "").strip()
    head: dict[str, Any] = {
        "section": "constitution", "title": f"{words['heading']} - {project_name.strip()}", "project_name": project_name.strip(),
        "status": "draft" if left or not who else "active", "owner": who or None, "created": today, "last_updated": today,
        "form": "written", "origin": choices.get("origin"), "based_on": values.get("based_on"),
        "purpose": choices.get("purpose"), "extension": choices.get("extension"), "stability": choices.get("stability"),
        "granted_by": who or None,
        "language": None if any(law.language for law in contract.laws) else lang,  # in one place: beside its rule, when there is one
    }
    out = [f"# {head['title']}", _block({k: v for k, v in head.items() if v is not None})]
    out.append(f"*{words['grant'].format(who=who)}*" if who else f"*{words['undefined']} {words['that']}.*")
    out.append(f"{words['manual']} [@ref: {contract.manual.split('#')[0]}]({contract.manual}).")
    if analysis:
        out.append(f"{words['analysis']}: [@ref: {ANALYSIS_FILE}]({ANALYSIS_FILE}#constitution-analysis).")
    open_choices = [CHOICES[name]["ask"][lang] for name in CHOICES if not choices.get(name)]
    if open_choices:
        out.append(f"*{words['undefined']} {' '.join(open_choices)}*")

    title = number = 0
    for placeholder in contract.placeholders:
        if placeholder.id == CHANGES and contract.laws:  # the last title but one
            title, number = title + 1, number + 1
            out += _laws_title(contract, title, number, choices.get("stability"), lang)
        rows = articles.get(placeholder.id) or []
        if not rows and not placeholder.required:
            continue  # an optional subject without an answer disappears
        title += 1
        name = placeholder.title[lang]
        out.append(f"## {words['title']} {_roman(title)} - {name}")
        out.append(_block({"section": f"constitution.title-{title}", "title": name, "defines": placeholder.id}))
        if not rows:
            out.append(f"*{words['undefined']} {placeholder.description[lang]}*")
        for article in rows:
            number += 1
            out += _numbered(article, "constitution", "###", number, _change(article, choices.get("stability")), lang)
    return "\n\n".join(out) + "\n"


def render_laws(contract: Contract, values: Mapping[str, Any], *, lang: str, today: str) -> dict[str, str]:
    """The file of each law, by its path. The values are those of :func:`render`, which checks what is still missing."""

    if problems := check_values(contract, values, draft=True):
        raise ConstitutionError(problems)
    files = {}
    for place, law in enumerate(contract.laws, 1):
        title = f"{_WORDS[lang]['law'].format(n=place)} - {law.title[lang]}"
        head = {"section": f"law.{law.id}", "title": title, "about": law.about[lang], "status": "active",
                "owner": (values.get("constituent") or "").strip() or None, "created": today, "last_updated": today,
                "language": lang if law.language else None}
        out = [f"# {title}", _block({k: v for k, v in head.items() if v is not None}), f"*{law.about[lang]}*"]
        for number, article in enumerate(law_articles(contract, values, law, lang), 1):
            out += _numbered(article, f"law.{law.id}", "##", number, "process", lang)
        files[contract.law_path(law)] = "\n\n".join(out) + "\n"
    return files


def _laws_title(contract: Contract, title: int, number: int, stability: str | None, lang: str) -> list[str]:
    """The title of the constitution that makes the laws mandatory, and links each one."""

    words, name = _WORDS[lang], contract.laws_title[lang]
    links = []
    for place, law in enumerate(contract.laws, 1):
        subject = law.title[lang][0].lower() + law.title[lang][1:]
        links.append(f"[@ref: {words['law'].format(n=place)}]({LAWS}/{law.id}.md#law.{law.id}), {subject}")
    article = {**contract.laws_article[lang], "items": links}
    return [f"## {words['title']} {_roman(title)} - {name}",
            _block({"section": f"constitution.title-{title}", "title": name, "defines": LAWS}),
            *_numbered(article, "constitution", "###", number, _change({}, stability), lang)]


def _fields(text: str) -> dict[str, Any]:
    """The simple values of the first metadata of a text; empty when it has none that can be read.

    This runs before the validation. Lists, mappings, and numbers stay out: with YAML aliases, or thousands of digits, they
    could take the server to be written, and no rule about a constitution uses them.
    """

    found = _METADATA.search(_lines(text))
    return _simple(found[2]) if found else {}


def _simple(block: str) -> dict[str, Any]:
    try:
        fields = yaml.safe_load(block)
    except (yaml.YAMLError, ValueError, RecursionError):
        fields = None
    return {k: v for k, v in fields.items() if isinstance(v, (str, bool, date))} if isinstance(fields, dict) else {}


def _lines(text: str) -> str:
    """The text with the line breaks of Unix, as the parser reads it."""

    return text.replace("\r\n", "\n").replace("\r", "\n")


def head_of(text: str) -> dict[str, Any]:
    """The metadata of a constitution; empty for one written by hand, without them."""

    fields = _fields(text)
    return fields if fields.get("section") == "constitution" else {}


def defined(text: str, subjects: set[str]) -> list[str]:
    """The titles of a constitution that define one of ``subjects``, such as ``done``, whole."""

    return [part for part in re.split(r"^(?=## )", _lines(text), flags=re.M)[1:] if str(_fields(part).get("defines")) in subjects]


def with_laws(text: str, contract: Contract, *, lang: str, today: str) -> tuple[str, str]:
    """``(the constitution with the list of the laws, the new title)``, for a constitution that exists.

    The title goes to the end, with the next numbers: nothing that exists changes, so that every citation stays right.
    """

    def last(pattern: str) -> int:
        return max((int(n) for n in re.findall(pattern, text, re.M)), default=0)

    title = last(r"^section: ['\"]?constitution\.title-(\d{1,6})") + 1
    number = max(last(r"^section: ['\"]?constitution\.art-(\d{1,6})"), last(r"^#+ +Art(?:\.|igo|icle) *(\d{1,6})")) + 1
    head = head_of(text)
    stability = head.get("stability") if head.get("stability") in _CHANGE else None
    added = "\n\n".join(_laws_title(contract, title, number, stability, lang)) + "\n"
    if "last_updated" in head:
        text = re.sub(r"^last_updated: [^\r\n]*", f"last_updated: '{today}'", text, count=1, flags=re.M)
    new = f"{text.rstrip()}\n\n" + added
    if not _split(new)[3] or new.rfind("<!--") > new.rfind("-->"):
        raise ConstitutionError(["the constitution ends inside a block of code or a comment that was not closed, and the list of the laws "
                                 "would be part of it: close it first"])
    if "\r\n" in text:
        new = f"{text.rstrip()}\r\n\r\n" + added.replace("\n", "\r\n")
    return new, added


def _change(article: Mapping[str, Any], stability: str | None) -> str | None:
    return (article.get("change") or _CHANGE[stability]) if stability else None


def _numbered(article: Mapping[str, Any], section: str, level: str, number: int, change: str | None, lang: str) -> list[str]:
    label = _WORDS[lang]["article"].format(n=_ordinal(number, lang))
    fields = {"section": f"{section}.art-{number}", "title": label, **({"change": change} if change else {})}
    return [f"{level} {label}", _block(fields), *article_lines(article, lang)]


def reading_text(files: Iterable[str], lang: str) -> str:
    """The same text for a person to read: the metadata becomes words, or disappears.

    It is made from the files themselves, so it cannot say anything that they do not have.
    """

    parts = []
    for text in files:
        text = _lines(text)
        blocks = [_simple(m[2]) for m in _METADATA.finditer(text)]
        differ = len({b["change"] for b in blocks if "change" in b}) > 1  # when equal, the stability already says it
        text = _METADATA.sub(lambda m: _in_words(f, lang, differ) if "section" in (f := _simple(m[2])) else m[0], text)
        text = re.sub(r"\[@ref: ([^\]]*)\]\([^)]*\)", r"\1", text)
        parts.append(re.sub(r"\n{3,}", "\n\n", text).strip())
    return "\n\n---\n\n".join(parts) + "\n"


def _in_words(fields: Mapping[str, Any], lang: str, differ: bool) -> str:
    if fields["section"] == "constitution":
        lines = [f"- {part['ask'][lang]} **{part['options'][fields[name]][lang][0]}**: {part['options'][fields[name]][lang][1]}"
                 for name, part in CHOICES.items() if fields.get(name)]
        if fields.get("based_on"):
            lines.append(f"- {_WORDS[lang]['based_on']} {fields['based_on']}")
        return "\n".join(lines)
    return f"*{_CHANGE_WORDS[lang][fields['change']]}*" if differ and "change" in fields else ""


def check_analysis(analysis: Any) -> list[str]:
    """Every problem of the classification made by the AI."""

    if not isinstance(analysis, dict) or set(analysis) != {*ANALYSIS, "permitted"}:
        return [f"analysis must have: {', '.join(ANALYSIS)}, permitted"]
    problems = []
    if analysis["permitted"] is not True:
        problems.append("analysis.permitted must be true: the person must allow the project to keep it")
    for name, part in ANALYSIS.items():
        given = analysis[name]
        if not isinstance(given, dict) or set(given) != {"class", "reason"}:
            problems.append(f"analysis.{name} must have a class and a reason")
            continue
        if not isinstance(given["class"], str) or given["class"] not in part["options"]:
            problems.append(f"analysis.{name}.class must be one of: {', '.join(part['options'])}")
        if problem := text_problem(given["reason"]):
            problems.append(f"analysis.{name}.reason {problem}")
    return problems


def render_analysis(analysis: Mapping[str, Any], *, lang: str, today: str) -> str:
    """The file with the first analysis: a forecast, because a new project has no practice yet."""

    if problems := check_analysis(analysis):
        raise ConstitutionError(problems)
    title = _WORDS[lang]["analysis"]
    head = {"section": "constitution-analysis", "title": title, "status": "active", "created": today, "written_by": "ai",
            "forecast": True, **{name: analysis[name]["class"] for name in ANALYSIS}}
    note = {
        "en": "Only the AI writes this text. It is a forecast: the project is new, and there is no practice yet.",
        "pt_br": "Só a IA escreve este texto. É uma previsão: o projeto é novo e ainda não há prática.",
    }[lang]
    out = [f"# {title}", _block(head), note]
    for name, part in ANALYSIS.items():
        out.append(f"## {part['ask'][lang]}")
        out.append(f"**{part['options'][analysis[name]['class']][lang][0].capitalize()}.** {analysis[name]['reason'].strip()}")
    return "\n\n".join(out) + "\n"


def article_lines(article: Mapping[str, Any], lang: str) -> list[str]:
    """The text of an article, with its items and paragraphs numbered."""

    words = _WORDS[lang]
    out = [article["text"].strip()]
    items = article.get("items") or []
    for index, text in enumerate(items):
        text = text.strip().rstrip(";.")
        end = "." if index == len(items) - 1 else f"; {words['and']}" if index == len(items) - 2 else ";"
        out.append(f"{_roman(index + 1)} – {text}{end}")
    paragraphs = article.get("paragraphs") or []
    for index, text in enumerate(paragraphs, 1):
        mark = words["sole"] if len(paragraphs) == 1 else f"§ {_ordinal(index, lang)}"
        out.append(f"{mark} {text.strip()}")
    return out


_HEADING_LINE = re.compile(r"^(#{1,6})\s")
_FENCE_LINE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_STRICT = ("semi_rigid", "rigid", "super_rigid", "immutable")


_ARTICLE_NAME = re.compile(r"(constitution|law\.[^\s.]+)\.art-")


def _split(text: str) -> tuple[dict[str, Any], str, dict[str, list[tuple[str, str]]], str]:
    """``(metadata, everything but the articles, {article: [(change, text)]}, list of the laws)`` of a constitution or a law."""

    blocks: list[tuple[int, list[str]]] = [(0, [])]
    fence = ""
    for line in _lines(text).splitlines(keepends=True):
        if marker := _FENCE_LINE.match(line):
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = ""
        elif not fence and (heading := _HEADING_LINE.match(line)):
            blocks.append((len(heading[1]), []))
        blocks[-1][1].append(line)
    head: dict[str, Any] = {}
    rest: list[str] = []
    articles: dict[str, list[tuple[str, str]]] = {}
    listed, defines = "", None  # the text of the title that lists the laws, whatever the numbers of its articles
    inside = 0  # level of the open article; its lower headings belong to it
    for level, lines in blocks:
        block = "".join(lines)
        if inside and level > inside:
            change, start = articles[name][-1]
            articles[name][-1] = (change, start + block)
            listed += block if defines == LAWS else ""
            continue
        inside = 0
        found = _METADATA.search(block)
        fields = _fields(block)
        name = str(fields.get("section", ""))
        if name == "constitution" and not head:
            head = fields
        if _ARTICLE_NAME.match(name):
            articles.setdefault(name, []).append((str(fields.get("change", "")), block))
            inside = level
            listed += block.replace(found[0], "").partition("\n")[2] if defines == LAWS else ""
        else:
            rest.append(block)
            defines = fields.get("defines")
    return head, "".join(rest), articles, listed


def is_law(text: str) -> bool:
    """Whether this file has articles of a law that do not change freely."""

    return any(name.startswith("law.") and change in ("process", "never") for name, rows in _split(text)[2].items() for change, _ in rows)


def protected_changes(before: str, after: str) -> tuple[list[str], list[str]]:
    """What a change of a constitution, or of a law, touches: ``(what never changes, what needs the process)``.

    A text without these marks, such as one written by hand, protects nothing, as in a local folder. The list of the
    laws is the exception: it needs the process even in a flexible constitution, because no law leaves in silence.
    """

    head, rest, articles, listed = _split(before)
    _, new_rest, new_articles, new_listed = _split(after)

    def same(old: list[tuple[str, str]] | None, new: list[tuple[str, str]] | None) -> bool:
        return [t.strip() for _, t in old or ()] == [t.strip() for _, t in new or ()]

    if head.get("stability") == "immutable":
        return (["an immutable constitution"] if before.strip() != after.strip() else []), []
    touched = [name for name in articles if not same(articles[name], new_articles.get(name))]
    never = [n for n in touched if any(change == "never" for change, _ in articles[n])]
    process = [n for n in touched if n not in never and any(change == "process" for change, _ in articles[n])]
    marked = head.get("stability") in _STRICT or any(c in ("never", "process") for a in articles.values() for c, _ in a)
    if marked:
        process += [f"{name} (new)" for name in new_articles if name not in articles]
        if rest.split() != new_rest.split():
            process.append("the text around the articles")
    if listed.split() != new_listed.split() and not never and not process:
        process.append("the list of the laws")
    return never, process
