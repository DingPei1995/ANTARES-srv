# -*- coding: utf-8 -*-
"""Architecture diagrams of the technical document (matplotlib, one PNG per figure and language).

    python diagrams.py en      -> figures/en/*.png
    python diagrams.py fr      -> figures/fr/*.png
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

HERE = os.path.dirname(os.path.abspath(__file__))

C = {
    "ui": ("#e0ecff", "#2f5fb3"),
    "core": ("#e3f6e8", "#2c7a44"),
    "safe": ("#fde7e7", "#b42323"),
    "ext": ("#f1f1f1", "#5b5b5b"),
    "data": ("#fff4d6", "#a7740c"),
    "agent": ("#efe5fb", "#6b3fb0"),
}

T = {
    "en": {
        "arch_title": "Layered architecture (one process)",
        "ui": "UI layer  (ui/, widgets/)\nwindows, pages, device tables, Set / STOP / ATK buttons",
        "scope": "Scope  (widgets/base.py)\nsubscriptions of a page, read-only handling, confirmation boxes",
        "poller": "Poller  (tango_access/poller.py)\nbackground reads, thread pool, Qt signal back",
        "gateway": "Gateway  (tango_access/gateway.py)\nTHE single door: read-only switch, interlocks, audit log",
        "backend": "Backend  (backend_tango.py | backend_sim.py)\nPyTango proxies, type conversion, 2nd lock",
        "tango": "Tango control system\n(device servers, database TANGO_HOST)",
        "config": "config/*.json\nlayout, settings,\nemergency, presets",
        "data": "data/interface.json\n(generated from\nthe COOX project)",
        "api": "api/service.py\nHTTP API  /  MCP server\n(agent rules)",
        "emerg": "EmergencyManager\npriority queue",
        "acq": "acquisition/\nscan engine, presets,\nanalyser",
        "proc_title": "Python Control's processes: independent programs, no shared memory",
        "srv_title": "ANTARES-srv on srv11 / srv12: programs, processes and data",
        "s_icons": "Desktop icons (install.sh): ANTARES main panel, Beamtime Assistant\n"
                   "run.sh: conda env 'antares', site/sitecustomize.py, access switch ~/.antares_access",
        "s_pc": "Python Control\nmain panel + panels\n(own process)",
        "s_bta": "Beamtime Assistant (one process)\nmain panel: Data storage, Current optics, cards\n"
                 "Samples & devices, Targets & positions (QuickAlignment)\n"
                 "Data acquisition (Python Control, in process)\nMotor positions, agent / MCP bridge",
        "s_av": "ARPES viewer\n(simplified copy, _apps/)\nown process, bridge",
        "s_dv": "Data viewer\n(Python Control)\nfiles only",
        "s_tango": "Tango control system (TANGO_HOST): motors, analyser i12-m-cx1/ex/mbs, ScanServer (read only)",
        "s_spool": "srv5 spool  <project>/.antares/\nwriting/ (scan .nxs)  file_list.json\nrequests/  viewer_cache/ (copies)",
        "s_ruche": "Ruche  antares-users/<proposal>/...\n(proposal account only; su helper)\n"
                   "antares-soleil/com-antares/... (direct)",
        "s_home": "shared home: ~/.antares_ruche_link.json, ~/.antares_current_optics.json,\nscan lock, window positions",
        "l_moves": "moves, scans", "l_files": ".nxs -> Ruche", "l_fetch": "fetch / list requests",
        "l_bridge": "bridge (buttons, agent)",
        "bta_title": "The Beamtime Assistant: modules and who calls whom",
        "b_ui": "ui/  main_panel.py (cards, Data storage, Current optics)  workbench.py (Samples & devices)\n"
                "targets.py + move_measure.py (Targets & positions, Go to position)  acquisition_host.py\n"
                "chamber.py (Motor positions, PositionsWindow = ARPES viewer's requests)  monitor.py (approvals)",
        "b_core": "assistant.py  Assistant: settings, data folder, journal, stage service (stage/),\n"
                  "beamline (control/beamline.py), proposals, experiment loop (loop/experiment.py)",
        "b_safe": "control/safety.py: order, limits, anti-collision  +  loop/proposals.py: approval queue\n"
                  "(every move of the Assistant; only the window approves)",
        "b_pc": "Python Control,\nused in place:\ngateway, scan engine,\nruche_link, Data\nacquisition windows",
        "b_qa": "_vendor/quickalignment\n(copied from\nANTARES-stage-\nalignment):\nmodel + windows",
        "b_av": "_apps/arpes_viewer\n(copy) adapted by\nviewer_app.py and\nviewer_side.py\n(Quick add, buttons)",
        "b_agent": "agent/: MCP server,\ntools (ACTING),\nworkflow text;\nui/workbench_link.py",
        "b_twin": "twin/ (frozen):\nworld.py (backend 'twin'),\napp.py, screenshots.py",
        "p_main": "Main panel + panels\n(run.sh control --tango)\nGateway, Poller",
        "p_acq": "Data acquisition\nscan windows + scan engine\n(in the Beamtime Assistant;\nalone only for scan tests)",
        "p_view": "Data_Viewer.pyw\nfiles only,\nnever talks to Tango",
        "p_mcp": "mcp_server (stdio)\nstarted by the MCP client",
        "p_apps": "apps/*.pyw\none panel alone\n(own process)",
        "p_tango": "Tango control system",
        "p_live": "scan_results/_live/\nlive.jsonl + *.npy\n(atomic writes)",
        "p_java": "ATKPanel / Jive / Astor\n(Java, started from the panels;\n-ro / -r / -db_ro when read-only)",
        "l_start": "starts", "l_reads": "reads / writes", "l_writes": "writes", "l_follows": "follows",
        "l_launch": "launches",
        "read_title": "Read path: the window thread never waits for Tango",
        "r1": "Widget\n(ValueField,\nStateChip)", "r2": "Scope.watch_attribute()\nsubscribe(key, callback)",
        "r3": "Poller loop\n(every poll_period_s)", "r4": "ThreadPoolExecutor\n(max_workers = 8)",
        "r5": "Gateway.read_attribute()\n(failures -> tango_read_errors.log)", "r6": "TangoBackend\nDeviceProxy cache",
        "r7": "Qt signal updated(key, payload)\nqueued to the window thread\n-> widget callback",
        "write_title": "Write path: confirmation and two independent locks",
        "w1": "Operator: types value,\nclicks Set", "w2": "Scope.write()\nconfirmation box\ncurrent -> new (default No)",
        "w3": "Gateway._guard()\nread-only?  interlock?\nlog SENT / REFUSED",
        "w4": "TangoBackend._guard()\nwrites_allowed()?\n(2nd lock)", "w5": "type check + conversion\n(NOT_WRITABLE, BAD_VALUE)",
        "w6": "proxy.write_attribute()", "w7": "actions.log\nOK / FAILED",
        "refused": "refused:\nnothing sent",
        "mem_title": "Life cycle of the readings of a window",
        "m1": "Window opened\nwidgets subscribe", "m2": "Values read\nonly for open windows",
        "m3": "Window closed\nScope.release():\nunsubscribe all", "m4": "+ 60 s (setting\nrelease_connections_after_s):\nidle DeviceProxy\nconnections dropped",
        "m5": "Child windows\nclose with parent",
        "ext_title": "From the COOX project to the Python interface (run once: python -m extract.build_model)",
        "e1": "engine/*.eng\nequipment instances\n(DeviceName=...)", "e2": "view/*.view\nscreens: where each\nvisual is placed",
        "e3": "res/business/*.cbvi\nmodel prop -> bean prop", "e4": "bean (Java)\ntangowidget.device.\nDeviceStateButton",
        "e5": "extract/coox_binary.py\nscanner of the undocumented\nbinary format", "e6": "extract/build_model.py\nfollows instance -> visual -> bean",
        "e7": "data/interface.json\n206 devices,\n113 equipment,\n127 screens", "e8": "config/layout.json\n(hand-written: panels, groups,\nnames, excluded devices)",
        "e9": "UI built at run time\nwith Qt layouts", "e10": "assets/images\nchamber drawings,\nsymbols",
    },
    "fr": {
        "arch_title": "Architecture en couches (un processus)",
        "ui": "Couche IHM  (ui/, widgets/)\nfenêtres, pages, tableaux d'appareils, boutons Set / STOP / ATK",
        "scope": "Scope  (widgets/base.py)\nabonnements d'une page, mode lecture seule, boîtes de confirmation",
        "poller": "Poller  (tango_access/poller.py)\nlectures en arrière-plan, pool de threads, signal Qt en retour",
        "gateway": "Gateway  (tango_access/gateway.py)\nLA porte unique : lecture seule, verrouillages, journal",
        "backend": "Backend  (backend_tango.py | backend_sim.py)\nproxys PyTango, conversion de types, 2e verrou",
        "tango": "Système de contrôle Tango\n(serveurs de devices, base TANGO_HOST)",
        "config": "config/*.json\nlayout, settings,\nemergency, presets",
        "data": "data/interface.json\n(généré depuis\nle projet COOX)",
        "api": "api/service.py\nAPI HTTP  /  serveur MCP\n(règles agents)",
        "emerg": "EmergencyManager\nfile à priorité",
        "acq": "acquisition/\nmoteur de scans,\npositions, analyseur",
        "proc_title": "Modèle de processus : programmes indépendants, aucune mémoire partagée",
        "p_main": "ANTARES.pyw\npanneau principal + panneaux\nGateway, Poller, API :8765",
        "p_acq": "Data_Acquisition.pyw\nfenêtres de scan + moteur\nGateway, Poller, API :8766",
        "p_view": "Data_Viewer.pyw\nfichiers uniquement,\njamais de Tango",
        "p_mcp": "mcp_server (stdio)\nlancé par le client MCP",
        "p_apps": "apps/*.pyw\nun panneau seul\n(son propre processus)",
        "p_tango": "Système de contrôle Tango",
        "p_live": "scan_results/_live/\nlive.jsonl + *.npy\n(écritures atomiques)",
        "p_java": "ATKPanel / Jive / Astor\n(Java, lancés depuis les panneaux ;\n-ro / -r / -db_ro en lecture seule)",
        "l_start": "lance", "l_reads": "lit / écrit", "l_writes": "écrit", "l_follows": "suit",
        "l_launch": "lance",
        "read_title": "Chemin de lecture : le thread de la fenêtre n'attend jamais Tango",
        "r1": "Widget\n(ValueField,\nStateChip)", "r2": "Scope.watch_attribute()\nsubscribe(clé, callback)",
        "r3": "Boucle du Poller\n(toutes les poll_period_s)", "r4": "ThreadPoolExecutor\n(max_workers = 8)",
        "r5": "Gateway.read_attribute()\n(échecs -> journal d'erreurs)", "r6": "TangoBackend\ncache de DeviceProxy",
        "r7": "signal Qt updated(clé, données)\nmis en file vers le thread fenêtre\n-> callback du widget",
        "write_title": "Chemin d'écriture : confirmation et deux verrous indépendants",
        "w1": "Opérateur : saisit la valeur,\nclique sur Set", "w2": "Scope.write()\nboîte de confirmation\nactuelle -> nouvelle (défaut Non)",
        "w3": "Gateway._guard()\nlecture seule ? verrouillage ?\njournal SENT / REFUSED",
        "w4": "TangoBackend._guard()\nwrites_allowed() ?\n(2e verrou)", "w5": "contrôle + conversion de type\n(NOT_WRITABLE, BAD_VALUE)",
        "w6": "proxy.write_attribute()", "w7": "actions.log\nOK / FAILED",
        "refused": "refusé :\nrien n'est envoyé",
        "mem_title": "Cycle de vie des lectures d'une fenêtre",
        "m1": "Fenêtre ouverte\nles widgets s'abonnent", "m2": "Valeurs lues\nseulement pour les\nfenêtres ouvertes",
        "m3": "Fenêtre fermée\nScope.release() :\ndésabonnement", "m4": "+ 60 s (paramètre\nrelease_connections_after_s) :\nconnexions DeviceProxy\ninactives libérées",
        "m5": "Les fenêtres filles\nse ferment avec le parent",
        "ext_title": "Du projet COOX à l'interface Python (une seule fois : python -m extract.build_model)",
        "e1": "engine/*.eng\ninstances d'équipement\n(DeviceName=...)", "e2": "view/*.view\nécrans : position de\nchaque visuel",
        "e3": "res/business/*.cbvi\npropriété modèle -> bean", "e4": "bean (Java)\ntangowidget.device.\nDeviceStateButton",
        "e5": "extract/coox_binary.py\nlecteur du format binaire\nnon documenté", "e6": "extract/build_model.py\nsuit instance -> visuel -> bean",
        "e7": "data/interface.json\n206 devices,\n113 équipements,\n127 écrans", "e8": "config/layout.json\n(écrit à la main : panneaux,\ngroupes, noms, exclusions)",
        "e9": "IHM construite à l'exécution\navec des layouts Qt", "e10": "assets/images\nschémas des\nenceintes, symboles",
    },
}


def box(ax, x, y, w, h, text, kind, size=9, bold=False):
    fill, edge = C[kind]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                fc=fill, ec=edge, lw=1.4))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size,
            color="#1d1d1d", fontweight="bold" if bold else "normal", linespacing=1.35)


def arrow(ax, p, q, text="", color="#444444", style="-|>", ls="-", size=8, offset=(0, 0)):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=13, color=color, lw=1.3, linestyle=ls,
                                 shrinkA=2, shrinkB=2))
    if text:
        ax.text((p[0] + q[0]) / 2 + offset[0], (p[1] + q[1]) / 2 + offset[1], text, fontsize=size, color=color,
                ha="center", va="center", bbox=dict(fc="white", ec="none", pad=1))


def canvas(w, h, title):
    fig, ax = plt.subplots(figsize=(w, h), dpi=200)
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")
    ax.text(0.1, h - 0.25, title, fontsize=11.5, fontweight="bold", color="#1d1d1d", va="center")
    return fig, ax


def save(fig, out, name):
    fig.savefig(os.path.join(out, name), bbox_inches="tight", facecolor="white")
    plt.close(fig)


def architecture(t, out):
    fig, ax = canvas(10, 7.2, t["arch_title"])
    x, w, h = 0.3, 6.4, 0.85
    rows = [("ui", "ui"), ("scope", "ui"), ("poller", "core"), ("gateway", "safe"), ("backend", "safe"), ("tango", "ext")]
    ys = [5.75, 4.75, 3.75, 2.75, 1.75, 0.45]
    for (key, kind), y in zip(rows, ys):
        box(ax, x, y, w, h, t[key], kind, 9, bold=key in ("gateway",))
    for i in range(len(ys) - 1):
        arrow(ax, (x + w / 2, ys[i]), (x + w / 2, ys[i + 1] + h), style="<|-|>")
    side = [("config", "data", 5.6), ("data", "data", 4.35), ("acq", "core", 3.1), ("emerg", "safe", 1.95), ("api", "agent", 0.6)]
    for key, kind, y in side:
        box(ax, 7.3, y, 2.5, 1.0, t[key], kind, 8.5)
    arrow(ax, (7.3, 6.1), (x + w, 6.15))
    arrow(ax, (7.3, 4.85), (x + w, 5.2))
    arrow(ax, (7.3, 3.6), (x + w, 3.2))
    arrow(ax, (7.3, 2.45), (x + w, 3.1))
    arrow(ax, (7.3, 1.1), (x + w, 2.95))
    save(fig, out, "architecture.png")


def processes(t, out):
    fig, ax = canvas(10.5, 6.2, t["proc_title"])
    box(ax, 0.2, 3.9, 3.0, 1.3, t["p_main"], "ui", 9)
    box(ax, 3.75, 3.9, 3.0, 1.3, t["p_acq"], "core", 9)
    box(ax, 7.3, 3.9, 3.0, 1.3, t["p_view"], "data", 9)
    box(ax, 0.2, 2.1, 2.5, 1.0, t["p_apps"], "ui", 8.5)
    box(ax, 7.3, 2.1, 3.0, 1.1, t["p_live"], "data", 8.5)
    box(ax, 3.75, 2.1, 3.0, 1.0, t["p_mcp"], "agent", 8.5)
    box(ax, 0.2, 0.2, 6.55, 0.9, t["p_tango"], "ext", 10, bold=True)
    box(ax, 7.3, 0.2, 3.0, 1.2, t["p_java"], "ext", 8)
    arrow(ax, (3.2, 4.55), (3.75, 4.55), t["l_start"], offset=(0, 0.22))
    arrow(ax, (6.75, 4.75), (7.3, 4.75), t["l_start"], offset=(0, 0.22))
    arrow(ax, (2.95, 3.9), (2.95, 1.1), t["l_reads"], style="<|-|>", offset=(0.0, -0.95))
    arrow(ax, (1.45, 2.1), (1.45, 1.1), "", style="<|-|>")
    arrow(ax, (5.25, 3.9), (5.25, 3.1), "", style="<|-|>")
    arrow(ax, (5.25, 2.1), (5.25, 1.1), t["l_reads"], style="<|-|>", offset=(0, 0))
    arrow(ax, (6.75, 4.1), (7.3, 2.9), t["l_writes"], offset=(-0.05, -0.15))
    arrow(ax, (8.8, 3.2), (8.8, 3.9), t["l_follows"], offset=(0.45, 0))
    arrow(ax, (7.3, 0.8), (6.75, 0.65), "", ls="--", color="#777777")
    save(fig, out, "processes.png")


def read_path(t, out):
    fig, ax = canvas(10.5, 5.4, t["read_title"])
    w, h = 2.9, 1.2
    top, low = 2.9, 0.7
    xs = [0.2, 3.75, 7.3]
    for x, k, kind in zip(xs, ["r1", "r2", "r3"], ["ui", "ui", "core"]):
        box(ax, x, top, w, h, t[k], kind, 9)
    for x, k, kind in zip(xs[::-1], ["r4", "r5", "r6"], ["core", "safe", "safe"]):
        box(ax, x, low, w, h, t[k], kind, 9)
    arrow(ax, (0.2 + w, top + h / 2), (3.75, top + h / 2))
    arrow(ax, (3.75 + w, top + h / 2), (7.3, top + h / 2))
    arrow(ax, (7.3 + w / 2, top), (7.3 + w / 2, low + h))
    arrow(ax, (7.3, low + h / 2), (3.75 + w, low + h / 2))
    arrow(ax, (3.75, low + h / 2), (0.2 + w, low + h / 2))
    ax.annotate("", xy=(0.2 + w / 2, top), xytext=(0.2 + w / 2, low + h),
                arrowprops=dict(arrowstyle="-|>", color="#2f5fb3", lw=1.6, linestyle="--"))
    ax.text(0.2 + w / 2 + 0.1, (top + low + h) / 2, t["r7"], fontsize=8, color="#2f5fb3", ha="left", va="center",
            bbox=dict(fc="white", ec="none", pad=1))
    save(fig, out, "read_path.png")


def write_path(t, out):
    fig, ax = canvas(10.5, 6.0, t["write_title"])
    w, h = 2.9, 1.25
    top, low = 3.2, 0.9
    xs = [0.2, 3.75, 7.3]
    for x, k, kind in zip(xs, ["w1", "w2", "w3"], ["ui", "ui", "safe"]):
        box(ax, x, top, w, h, t[k], kind, 9, bold=k == "w3")
    for x, k, kind in zip(xs[::-1], ["w4", "w5", "w6"], ["safe", "core", "ext"]):
        box(ax, x, low, w, h, t[k], kind, 9, bold=k == "w4")
    arrow(ax, (0.2 + w, top + h / 2), (3.75, top + h / 2))
    arrow(ax, (3.75 + w, top + h / 2), (7.3, top + h / 2))
    arrow(ax, (7.3 + w / 2, top), (7.3 + w / 2, low + h))
    arrow(ax, (7.3, low + h / 2), (3.75 + w, low + h / 2))
    arrow(ax, (3.75, low + h / 2), (0.2 + w, low + h / 2))
    ax.text(0.2 + w / 2, low - 0.35, t["w7"].replace("\n", "  "), ha="center", fontsize=8.5, color="#a7740c")
    for x in (3.75, 7.3):                               # refusals of the confirmation box and of the Gateway
        arrow(ax, (x + w / 2, top + h), (x + w / 2, top + h + 0.45), "", color="#b42323")
        ax.text(x + w / 2 + 0.95, top + h + 0.35, t["refused"].replace("\n", " "), ha="center", fontsize=8,
                color="#b42323")
    arrow(ax, (7.3 + w / 2, low), (7.3 + w / 2, low - 0.45), "", color="#b42323")
    ax.text(7.3 + w / 2 + 0.95, low - 0.42, t["refused"].replace("\n", " "), ha="center", fontsize=8, color="#b42323")
    save(fig, out, "write_path.png")


def memory(t, out):
    fig, ax = canvas(11.0, 3.9, t["mem_title"])
    w, gap = 2.35, 0.32
    xs = [0.2 + i * (w + gap) for i in range(4)]
    keys = ["m1", "m2", "m3", "m4"]
    kinds = ["ui", "core", "ui", "safe"]
    for x, k, kind in zip(xs, keys, kinds):
        box(ax, x, 1.6, w, 1.45, t[k], kind, 8.4)
    for a, b in zip(xs[:-1], xs[1:]):
        arrow(ax, (a + w, 2.32), (b, 2.32))
    ax.plot([0.2, 10.6], [1.2, 1.2], color="#999999", lw=1)
    for x, lab in zip(xs, ["t0", "t0 ... t1", "t1", "t1 + 60 s"]):
        ax.plot([x + w / 2, x + w / 2], [1.12, 1.28], color="#999999")
        ax.text(x + w / 2, 0.92, lab, ha="center", fontsize=8.5, color="#555555")
    ax.text(0.2, 0.45, "* " + t["m5"].replace("\n", " "), fontsize=8.5, color="#2f5fb3", style="italic")
    save(fig, out, "memory.png")


def extraction(t, out):
    fig, ax = canvas(10.5, 5.6, t["ext_title"])
    for i, k in enumerate(["e1", "e2", "e3", "e4"]):
        box(ax, 0.2 + i * 2.6, 3.7, 2.3, 1.15, t[k], "ext", 8.3)
        if i:
            arrow(ax, (0.2 + i * 2.6 - 0.3, 4.27), (0.2 + i * 2.6, 4.27))
    box(ax, 0.2, 1.95, 3.6, 1.1, t["e5"], "core", 8.5)
    box(ax, 4.2, 1.95, 3.6, 1.1, t["e6"], "core", 8.5)
    arrow(ax, (3.8, 2.5), (4.2, 2.5))
    arrow(ax, (5.2, 3.7), (5.2, 3.05))
    box(ax, 8.2, 1.95, 2.1, 1.1, t["e7"], "data", 8)
    arrow(ax, (7.8, 2.5), (8.2, 2.5))
    box(ax, 0.2, 0.25, 3.6, 1.1, t["e8"], "data", 8.3)
    box(ax, 4.2, 0.25, 3.6, 1.1, t["e9"], "ui", 9)
    box(ax, 8.2, 0.25, 2.1, 1.1, t["e10"], "data", 7.8)
    arrow(ax, (3.8, 0.8), (4.2, 0.8))
    arrow(ax, (9.25, 1.95), (7.8, 1.1))
    arrow(ax, (8.2, 0.8), (7.8, 0.8))
    save(fig, out, "extraction.png")


def srv_overview(t, out):
    fig, ax = canvas(11, 7.6, t["srv_title"])
    box(ax, 0.2, 6.35, 10.6, 0.75, t["s_icons"], "ext", 8.5)
    box(ax, 0.2, 4.2, 2.3, 1.6, t["s_pc"], "ui", 8.5)
    box(ax, 2.8, 3.75, 4.6, 2.05, t["s_bta"], "core", 8.2)
    box(ax, 7.7, 4.75, 3.1, 1.05, t["s_av"], "ui", 8.3)
    box(ax, 7.7, 3.4, 2.2, 1.0, t["s_dv"], "data", 8.3)
    box(ax, 0.2, 2.45, 6.1, 0.75, t["s_tango"].replace(": ", ":\n", 1), "ext", 8.5)
    box(ax, 0.2, 0.25, 5.0, 1.55, t["s_ruche"], "safe", 8.3)
    box(ax, 5.6, 0.25, 5.2, 1.55, t["s_spool"], "data", 8.3)
    arrow(ax, (1.35, 6.35), (1.35, 5.8))
    arrow(ax, (5.1, 6.35), (5.1, 5.8))
    arrow(ax, (1.35, 4.2), (1.35, 3.2), "", style="<|-|>")
    arrow(ax, (4.0, 3.75), (4.0, 3.2), t["l_moves"], style="<|-|>", offset=(0.75, 0))
    arrow(ax, (7.4, 5.25), (7.7, 5.25), t["l_bridge"], style="<|-|>", offset=(0, 0.3))
    arrow(ax, (7.4, 3.95), (7.7, 3.9))
    arrow(ax, (6.9, 3.75), (6.9, 1.8), t["l_files"], offset=(0.7, 0.4))
    arrow(ax, (10.4, 4.75), (10.4, 1.8), t["l_fetch"], ls="--", offset=(-0.15, -0.6), size=7.5)
    arrow(ax, (5.6, 1.0), (5.2, 1.0), "", style="<|-|>")
    ax.text(0.2, -0.1, t["s_home"].replace("\n", "  "), fontsize=8, color="#555555", va="top")
    save(fig, out, "srv_overview.png")


def assistant_modules(t, out):
    fig, ax = canvas(11, 6.6, t["bta_title"])
    box(ax, 0.2, 4.75, 10.6, 1.25, t["b_ui"], "ui", 8.4)
    box(ax, 0.2, 3.35, 10.6, 0.95, t["b_core"], "core", 8.6)
    box(ax, 0.2, 2.1, 10.6, 0.85, t["b_safe"], "safe", 8.6, bold=True)
    w = 2.0
    for n, (key, kind) in enumerate([("b_pc", "ext"), ("b_qa", "data"), ("b_av", "data"), ("b_agent", "agent"),
                                     ("b_twin", "ext")]):
        box(ax, 0.2 + n * 2.15, 0.2, w, 1.5, t[key], kind, 7.4)
    arrow(ax, (5.5, 4.75), (5.5, 4.3), "", style="<|-|>")
    arrow(ax, (5.5, 3.35), (5.5, 2.95))
    arrow(ax, (1.2, 2.1), (1.2, 1.7))
    save(fig, out, "assistant_modules.png")


def main(lang):
    out = os.path.join(HERE, "figures", lang)
    os.makedirs(out, exist_ok=True)
    t = T[lang]
    for f in (architecture, processes, read_path, write_path, memory, extraction):
        f(t, out)
    if "srv_title" in t:                        # the diagrams of the combined document (English only)
        srv_overview(t, out)
        assistant_modules(t, out)
    print("figures written to", os.path.abspath(out))


if __name__ == "__main__":
    for lang in (sys.argv[1:] or ["en", "fr"]):
        main(lang)
