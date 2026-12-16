"""Static dashboard build into site/. No JavaScript."""
from __future__ import annotations
import shutil
from jinja2 import Environment, FileSystemLoader, select_autoescape
from . import config, views


def build(out=None) -> list[str]:
    out = out or config.SITE
    env = Environment(loader=FileSystemLoader(str(config.ROOT / "src/autopilot/templates")), autoescape=select_autoescape(["html"]))
    v = views.build()
    if out.exists():
        shutil.rmtree(out)
    pages = {"karthik/index.html": ("karthik.html", {"view": "karthik", "title": "Investment desk", "root": "../"}),
             "anand/index.html": ("anand.html", {"view": "anand", "title": "Owner summary", "root": "../"})}
    for f in v["families"]:
        pages[f"family/{f['family_id']}/index.html"] = ("family.html", {"view": "family", "title": f["family_name"], "root": "../../", "fam": f})
    written = []
    for path, (tpl, ctx) in pages.items():
        p = out / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(env.get_template(tpl).render(v=v, **ctx))
        written.append(path)
    (out / "index.html").write_text(env.get_template("anand.html").render(v=v, view="anand", title="Owner summary", root="./"))
    (out / ".nojekyll").write_text("")
    return written
