from pathlib import Path

import markdown
from django.http import Http404
from django.shortcuts import render
from django.utils.html import mark_safe
from markdown.extensions.tables import TableExtension

PAGES = Path(__file__).resolve().parent / "pages"


def info(request):
    return render(request, "about/info.html")


def tos(request):
    return render(request, "about/tos.html")


def help(request, page="index"):
    try:
        path = (PAGES / f"{page}.md").resolve(strict=True)
    except OSError:
        raise Http404 from None
    if path.parent != PAGES or path.suffix != ".md" or not path.is_file():
        raise Http404

    # Only the bundled help documents are trusted to contain HTML.
    text = path.read_text(encoding="utf-8")
    html = markdown.markdown(text, extensions=[TableExtension()])

    return render(request, "about/help.html", context={"file": mark_safe(html)})
