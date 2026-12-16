"""Build the offline catalogue and Markdown files. Python 3.10+; standard library."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.request
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
DATA = ROOT / "data" / "catalog.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(db):
    datetime.date.fromisoformat(db["checked"])
    for field in ("brand", "library", "services"):
        require(db[field].strip() and "\n" not in db[field], field)
    ids = {c["id"] for c in db["cards"]}
    require(len(ids) == len(db["cards"]) > 0, "Empty or duplicate ids")
    for key, s in db["sources"].items():
        require(re.fullmatch(r"[a-z0-9-]+", key), key)
        require(re.fullmatch(r"[a-f0-9]{64}", s["sha256"]), key)
        for link in (s["url"], s.get("page", s["url"]), db["site"]):
            url = urlparse(link)
            require(url.scheme == "https" and url.netloc and not url.fragment, link)
    seen = {}
    summaries = set()
    for c in db["cards"]:
        key = c["id"]
        require(re.fullmatch(r"FR-[A-Z0-9]+-[0-9]{3,}", key), key)
        for field in ("prepared_by", "category", "title", "summary", "question", "answer", "read", "caution"):
            require(c[field].strip() and "\n" not in c[field], key + " " + field)
        summary = c["summary"].strip().casefold()
        require(summary not in summaries and "|" not in summary, key + " duplicate or invalid summary")
        summaries.add(summary)
        require(set(c["related"]) <= ids - {key}, key + " related")
        refs = c["refs"]
        require(len(refs) == len({r["url"] for r in refs}) > 0, key + " duplicate/empty")
        for r in refs:
            s = db["sources"][r["source"]]
            require(type(r["pdf"]) is int and 1 <= r["pdf"] <= s["pages"], key + " pdf")
            require(r["sheet"].strip() and r["note"].strip(), key + " reference")
            require(r["url"] == s["url"] + "#page=" + str(r["pdf"]), key + " link")
            require(seen.setdefault(r["url"], r["sheet"]) == r["sheet"], key + " conflicting sheet")
    return len(seen)


def check_sources(db):
    # A PDF fragment is resolved by the viewer locally. Fetch each file only once.
    for s in db["sources"].values():
        req = urllib.request.Request(s["url"], headers={"User-Agent": f'FacadeNodes/{db["version"]} (PDF link check)'})
        h = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=40) as response:
            require(response.status == 200 and response.geturl().startswith("https://"), s["url"])
            start = response.read(5)
            require(start == b"%PDF-", s["url"] + " is not a PDF")
            h.update(start)
            while chunk := response.read(1024 * 512):
                h.update(chunk)
        require(h.hexdigest() == s["sha256"], s["url"] + " changed. Review page numbers and notes before updating.")
        print("PDF OK", s["label"])


def render(db, n):
    src = db["sources"]
    cards = {c["id"]: c for c in db["cards"]}
    dt = datetime.date.fromisoformat(db["checked"]).strftime("%d.%m.%Y")
    home = f'[{db["brand"]}]({db["site"]})'
    services = f'{db["services"]} — [{urlparse(db["site"]).hostname}]({db["site"]})'
    out = {}
    categories = list(dict.fromkeys(c["category"] for c in cards.values()))
    index = [f'# {db["brand"]} · Узлы вентфасадов из керамогранита', "",
             f'Команда {home} подготовила указатель по альбомам технических решений (АТР) для навесных вентилируемых фасадов. '
             "Выберите участок фасада, сравните варианты крепления или примыкания и откройте чертёж в исходном альбоме.", "",
             f'**Карточки — {len(cards)} · Разделы — {len(categories)} · Страницы PDF — {n} · Альбомы — {len(src)}**', "",
             " · ".join(f'[{cat}](#{cat.lower().replace(" ", "-")})' for cat in categories), "",
             "## Как найти нужный разрез", "",
             "Например, вам нужен **боковой откос окна** при креплении каркаса в межэтажное перекрытие.", "",
             "1. Откройте [FR-KG-005](nodes/FR-KG-005.md). В одной карточке собраны варианты из трёх альбомов.",
             "2. В разделе «Первоисточники» найдите разрез Г–Г в альбоме ГК «Фасадные решения». "
             "У трёх схем каркаса одинаковое обозначение разреза, поэтому выбирайте по описанию в строке.",
             "3. Для межэтажной схемы откройте страницу **76** PDF. В рамке чертежа указан лист **73**.", "",
             "Для поиска по тексту скачайте [catalog.html](catalog.html) и откройте файл в браузере. "
             "Попробуйте запросы `отлив`, `VIO.311` или `1200×600`. Поиск и фильтры работают без сети. "
             "Для перехода к чертежам нужен интернет.", "",
             "> " + db["purpose"] + " Решение для здания принимает проектировщик по документации конкретной системы.", "",
             f'Версия {db["version"]} · Сверка листов {dt}', "",
             "[Реестр альбомов](SOURCES.md) · [Данные JSON](data/catalog.json) · [Правила обновления](CONTRIBUTING.md)", ""]
    for cat in categories:
        index += [f"## {cat}", "", "| Карточка | Что показано на листах | Страниц PDF |", "| --- | --- | ---: |"]
        for k, c in cards.items():
            if c["category"] == cat:
                index += [f'| [{c["title"]}](nodes/{k}.md) · {k} | {c["summary"]} | {len(c["refs"])} |']
        index.append("")
    index += ["## Как читать ссылки", "",
              "Код FR-KG обозначает тему в библиотеке FACADE.RU. Один лист может относиться к нескольким темам. "
              "В общем счётчике каждая страница учтена один раз.", "",
              "В VFH Ceramics указан номер печатной страницы. У других источников указан лист в рамке. "
              "Если просмотрщик открыл начало альбома, введите номер из колонки PDF в счётчик страниц. "
              "При несовпадении заголовка проверьте издание в [реестре](SOURCES.md).", "",
              "Если ссылаетесь на разбор, укажите FACADE.RU, код и ссылку на карточку. Для ссылки на чертёж "
              "укажите название и редакцию альбома, лист и адрес оригинала.", "",
              "Чертежи, PDF и CAD-файлы в репозиторий не входят. Публикация указателя не означает одобрения со стороны организаций, чьи материалы упомянуты.", "",
              services]
    out["README.md"] = index
    registry = ["# Альбомы и номера страниц", "", "[К каталогу](README.md) · Сверка " + dt, "",
                "Ссылки ведут к внешним публикациям. Для каждого файла зафиксированы объём и контрольная сумма SHA-256. "
                "Совпадение суммы подтверждает, что проверяется тот же файл. Дата в адресе сайта не заменяет редакцию альбома.", ""]
    for key, s in src.items():
        subset = sorted({r["pdf"] for c in cards.values() for r in c["refs"] if r["source"] == key})
        links = f'[Открыть PDF]({s["url"]})'
        if s.get("page"):
            links += f' · [Страница с документами]({s["page"]})'
        registry += [f'## {s["label"]}', "", s["title"] + ".", "",
                     s["publisher"] + " · " + s["edition"] + ".", "",
                     f'{links} · В PDF {s["pages"]} стр. · В указателе {len(subset)} стр.', "",
                     s["note"], "", f'SHA-256 `{s["sha256"]}`', ""]
    registry += ["## Границы проверки", "",
                 "Составитель сверил названия и виды, печатные номера и позиции в PDF. Указатель помогает найти исходный чертёж. "
                 "В нём нет проверки прочности, комплектности спецификаций, пожарной безопасности или пригодности узла для здания. "
                 "Одинаковая задача в разных сериях не подтверждает взаимозаменяемость элементов.", "",
                 "Оригинальные тексты и графика остаются у их правообладателей. Этот репозиторий не предоставляет лицензий на материалы по внешним ссылкам."]
    out["SOURCES.md"] = registry
    for k, c in cards.items():
        lines = [f'**{home} · {db["library"]}**', "",
                 f'# {k}. {c["title"]}', "",
                 c["summary"], "",
                 f'[Керамогранит](../README.md) / {c["category"]} · [К первоисточникам ↓](#первоисточники)', "",
                 f'Разбор подготовлен **{c["prepared_by"]}** по технической документации производителей.', "",
                 services, "",
                 "## " + c["question"], "", c["answer"], "",
                 "## На что смотреть", "", c["read"], "", "**Ограничение.** " + c["caution"], "",
                 "## Близкие задачи", ""]
        lines += [f'- [{cards[r]["title"]}]({r}.md)' for r in c["related"]]
        lines += ["", "> " + db["purpose"], "",
                 "## Первоисточники", "",
                 "[Издания и контрольные суммы](../SOURCES.md) · Сверка " + dt + ".", "",
                 "Ссылки открывают оригинальные альбомы. Если открылся титульный лист, введите в просмотрщике номер из колонки PDF.", "",
                 "| Система или источник | Что показано | Лист или стр. издания | PDF |", "| --- | --- | ---: | ---: |"]
        for r in c["refs"]:
            s = src[r["source"]]
            sheet = ("стр. " if r["source"] == "u" else "л. ") + r["sheet"]
            lines += [f'| {s["label"]} | {r["note"]} | {sheet} | [стр. {r["pdf"]} ↗]({r["url"]}) |']
        out["nodes/" + k + ".md"] = lines
    results = {p:"\n".join(lines).strip()+"\n" for p,lines in out.items()}
    templ = (TOOLS / "catalog.template.html").read_text(encoding="utf-8")
    payload = json.dumps(db, ensure_ascii=False, separators=(",",":")).replace("<","\\u003c")
    require(templ.count("@@DATA@@") == 1, "Template marker")
    results["catalog.html"] = templ.replace("@@DATA@@", payload)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare generated files with catalogue without writing")
    parser.add_argument("--online", action="store_true", help="Fetch the external PDFs in memory and check SHA-256")
    args = parser.parse_args()
    db = json.loads(DATA.read_text(encoding="utf-8-sig"))
    pages = validate(db)
    if args.online:
        check_sources(db)
    files = render(db, pages)
    for name, content in files.items():
        path = ROOT / name
        if args.check:
            require(path.exists() and path.read_text(encoding="utf-8") == content, "Rebuild " + name)
        else:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(content, encoding="utf-8", newline="\n")
    for name, content in files.items():
        if name.endswith(".md"):
            for link in re.findall(r'\]\(([^)]+)\)', content):
                if link.startswith("#"):
                    headings = re.findall(r"^#+ (.+)$", content, re.MULTILINE)
                    require(link[1:] in {h.lower().replace(" ", "-") for h in headings}, "Missing heading " + link)
                elif not link.startswith("https://"):
                    require((ROOT / name).parent.joinpath(link).is_file(), "Missing link " + link)
    require(not [p for p in (ROOT/"nodes").glob("*.md") if "nodes/"+p.name not in files], "Orphan Markdown file")
    print("OK:", len(db["cards"]), "cards,", pages, "unique PDF pages,", len(db["sources"]), "sources")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
