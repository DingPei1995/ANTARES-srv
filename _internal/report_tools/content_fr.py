# -*- coding: utf-8 -*-
"""Texte français du document technique. Mêmes blocs que content_en.py ; les extraits de code
(snippets.py) restent dans leur langue d'origine (anglais)."""

META = {
    "file": "ANTARES_PythonVersion_Document_Technique_FR.pdf",
    "title": "Interface de la ligne ANTARES - version Python - Document technique",
    "author": "Ligne de lumière ANTARES",
    "subject": "Architecture, IHM, connexion Tango, mode lecture seule, comparaison avec COOX",
    "cover_kicker": "SYNCHROTRON SOLEIL  \u00b7  LIGNE ANTARES",
    "cover_title": "Interface ANTARES \u2013 version Python",
    "cover_subtitle": "Document technique : architecture, IHM, connexion Tango et comparaison avec COOX",
    "header": "Interface ANTARES \u2013 version Python \u2013 Document technique",
    "header_right": "Version 1.0 \u00b7 17 novembre 2026",
    "footer": "Préparé pour le service informatique de SOLEIL (ICA) \u00b7 code : D:\\AntaresSupervision\\PythonVersion",
    "page": "Page",
    "toc": "Sommaire",
    "cover_blocks": [
        ("p", "Ce document décrit la structure de la nouvelle interface Python de la ligne ANTARES (dossier "
              "`PythonVersion`), qui remplace le projet de supervision COOX pour le matériel de la ligne. Il s'adresse au "
              "service informatique de SOLEIL : il explique comment le programme est construit, comment l'interface "
              "graphique est reliée au code et à Tango, comment la mémoire et les connexions sont maîtrisées, comment le "
              "mode lecture seule protège la ligne, et à quel écran COOX correspond chaque fonction. Chaque partie donne "
              "de courts extraits du code source réel."),
        ("table", (["Élément", "Valeur"], [
            ["Programme", "Interface ANTARES, version Python (`PythonVersion`)"],
            ["Technologies", "Python 3 (3.14.7 sur le PC d'exploitation), PyQt5, PyTango 10.3.2, numpy ; matplotlib pour le schéma de la platine"],
            ["Taille", "environ 16 000 lignes de Python dans 73 fichiers ; aucune partie compilée"],
            ["Remplace", "le projet COOX de la ligne (`COOXVersion`) pour l'affichage et le pilotage du matériel"],
            ["État au 17 nov. 2026", "utilisation en lecture seule sur le vrai système Tango d'ANTARES vérifiée (12 nov. 2026) ; "
                                      "rien n'a encore été écrit ni envoyé à la ligne"],
            ["Public", "Service informatique de SOLEIL (ICA), personnel de la ligne"],
        ], [1, 3.2])),
        ("note", "**Conventions.** Les extraits de code sont copiés des sources et raccourcis ; `...` marque des lignes "
                 "supprimées. Ils sont laissés dans leur langue d'origine (commentaires en anglais). Les chemins sont relatifs "
                 "au dossier `PythonVersion`. Les captures d'écran proviennent des tests automatiques : elles sont produites "
                 "hors écran avec le **backend de simulation** (appareils fictifs), où les tests déverrouillent le contrôle, "
                 "d'où l'indication « CONTROL ENABLED ». Le programme lui-même démarre toujours en lecture seule."),
    ],
}

BLOCKS = [
    # ------------------------------------------------------------------ 1
    ("h1", "Introduction"),
    ("h2", "Objet du document"),
    ("p", "La ligne ANTARES était pilotée par un projet de supervision COOX : un ensemble d'écrans, construits dans "
          "l'éditeur graphique COOX, qui affichent et commandent les devices Tango de la ligne. La version Python conserve "
          "les fonctions de ces écrans mais reconstruit le programme autour de quelques règles explicites : une seule "
          "porte vers Tango, un mode lecture seule actif par défaut, des fenêtres qui ne lisent que lorsqu'elles sont "
          "ouvertes, des programmes séparés pour le contrôle, l'acquisition et l'affichage des données, et une "
          "description de l'interface dans des fichiers JSON lisibles."),
    ("p", "Ce document répond aux questions qu'un service informatique pose habituellement sur un tel programme :"),
    ("ul", [
        "Comment le programme est-il structuré, et où se trouve chaque responsabilité dans le code ? (sections 2 et 4)",
        "Que voit l'opérateur, et comment une fenêtre est-elle construite à partir de fichiers de configuration ? (section 3)",
        "Comment la mémoire, les threads et les connexions Tango sont-ils maîtrisés ? (section 5)",
        "Comment la ligne est-elle protégée : lecture seule, confirmations, journal, actions d'urgence ? (section 6)",
        "Comment le programme dialogue-t-il avec Tango, et qu'a-t-on appris sur le vrai système ? (section 7)",
        "Qu'est-ce qui change par rapport à COOX, et de quel écran COOX vient chaque fonction ? (sections 11 et 12)",
    ]),
    ("h2", "Contexte : de COOX à Python"),
    ("p", "Le projet COOX est stocké dans des fichiers binaires non documentés (`.view`, `.cbvi`, `.cview`, `.cbus`, "
          "`.lay`, `.eng`). La version Python ne recopie pas les écrans COOX au pixel près. Une étape d'extraction "
          "exécutée une seule fois (`extract/`) lit les fichiers COOX et écrit ce dont l'interface a besoin - devices, "
          "équipements, connexions des vannes, schémas des enceintes et noms - dans `data/interface.json`. Les panneaux "
          "sont ensuite décrits dans `config/layout.json` et construits à l'exécution avec des layouts Qt. Le projet COOX "
          "n'est nécessaire que pour régénérer ces données ; le dossier Python peut être copié seul sur un autre PC."),
    ("h2", "État actuel"),
    ("table", ["Domaine", "État", "Preuve"], [
        ["Toutes les fenêtres, panneaux et fenêtres filles", "Vérifié en simulation", "`tests/test_ui_panels.py`, 81 contrôles (hors écran)"],
        ["Data viewer (coupes 2D, cartes, images SPEM)", "Vérifié en simulation", "`tests/test_viewer.py`, 28 contrôles, taille d'image réelle 800 x 983"],
        ["Layout, verrouillage, positions en un clic, urgence, règles des agents", "Vérifié en simulation", "`tests/test_presets_interlock.py`, 43 contrôles"],
        ["Lecture, écriture, commandes, conversion de types, les deux verrous", "Vérifié avec PyTango 10.3.2 réel et des devices de test locaux", "`tests/test_tango_backend.py`, 49 contrôles"],
        ["Protocole MCP et référence API générée", "Vérifié", "`tests/test_catalog.py`, 10 contrôles"],
        ["Lecture sur le vrai système Tango d'ANTARES", "**Vérifié le 12 nov. 2026**", "206 devices testés, 177 entièrement corrects ; les autres ne sont pas utilisés par l'interface ou ont été retirés"],
        ["ATKPanel, Jive, Astor lancés depuis le programme", "**Vérifié le 12 nov. 2026**", "`logs/atk_test/`"],
        ["Suivi en lecture seule d'une mesure de carte COOX en cours", "**Vérifié le 12 nov. 2026**", "`logs/acquisition_monitor/`"],
        ["Écritures, commandes, moteurs, actions d'urgence, acquisition MBS, enregistrement NeXus", "**Pas encore fait**", "prévu pas à pas (section 14)"],
    ], [2.4, 1.6, 2.6]),
    ("h2", "Chiffres clés"),
    ("tiles", [("16 000", "lignes de Python, 73 fichiers"), ("206", "devices Tango connus de l'interface"),
               ("113", "équipements (vannes, pompes, jauges...)"), ("3 + 1", "programmes : panneau principal, acquisition, viewer + serveur MCP"),
               ("1", "porte vers Tango : `tango_access/gateway.py`"), ("2", "verrous lecture seule indépendants"),
               ("34", "outils MCP (dont 10 agissent)"), ("211", "contrôles automatiques dans 5 scripts de test")]),
    ("h2", "Glossaire"),
    ("table", ["Terme", "Sens dans ce document"], [
        ["COOX", "L'ancien projet de supervision de la ligne : écrans réalisés dans un éditeur graphique Java, stockés en fichiers binaires"],
        ["Séquence Passerelle", "Un workflow COOX (fichier `.moml`) qui exécute un scan, une prise d'origine ou une position prédéfinie"],
        ["Device / attribut / commande", "Notions Tango : un device (p. ex. `i12-m-cx1/ex/pi`) possède des attributs (valeurs) et des commandes"],
        ["Consigne", "Un attribut que l'opérateur peut modifier (« nouvelle valeur + Set »)"],
        ["State composer", "Device Tango qui regroupe des moteurs ; son `StopAll` est utilisé par les boutons STOP de groupe"],
        ["Gateway", "L'objet unique par lequel le programme lit et agit (`tango_access/gateway.py`)"],
        ["Interrupteur lecture seule", "`read_only` dans `config/settings.json` et la case « Read-only » de chaque en-tête"],
        ["ATKPanel, Jive, Astor", "Outils Java de SOLEIL : panneau générique de device, navigateur de la base Tango, gestion des serveurs"],
        ["MBS", "L'analyseur d'électrons ; son programme LabVIEW est le device Tango `i12-m-cx1/ex/mbs`"],
        ["MCP", "Model Context Protocol : la façon dont un agent d'IA appelle les outils du programme"],
        ["Backend de simulation", "Appareils fictifs utilisés pour les tests et les captures ; aucune connexion à Tango"],
    ], [1.6, 5]),

    # ------------------------------------------------------------------ 2
    ("h1", "Architecture générale"),
    ("h2", "Principes de conception"),
    ("ul", [
        "**Une seule porte vers le matériel.** Chaque lecture et chaque action passe par un seul objet, la `Gateway`. "
        "Aucun widget, scan ou appel d'API n'importe PyTango ; seul `tango_access/backend_tango.py` le fait.",
        "**Sûr par défaut.** Le programme démarre en lecture seule. Le déverrouillage exige un paramètre *et* une action "
        "dans la fenêtre, et chaque écriture demande encore une confirmation.",
        "**La configuration, et non le code, décrit l'interface.** Panneaux, groupes, noms, le STOP de chaque groupe et "
        "les devices masqués sont dans `config/layout.json` ; les paramètres de sécurité dans `config/settings.json`.",
        "**Ne lire que ce qui est affiché.** Une fenêtre s'abonne à ses valeurs à l'ouverture et se désabonne à la "
        "fermeture ; les connexions Tango inutilisées sont libérées.",
        "**Programmes séparés.** Panneaux de contrôle, acquisition et affichage des données tournent dans des processus "
        "séparés, sans mémoire partagée : un problème dans l'un ne peut pas bloquer les autres.",
        "**Fermer n'agit jamais.** Arrêter, fermer ou planter le programme n'envoie rien à la ligne.",
        "**Testable sans ligne.** Un backend de simulation avec des appareils fictifs permet de tester hors écran chaque "
        "fenêtre et chaque scan.",
    ]),
    ("h2", "Couches d'un programme"),
    ("fig", "architecture.png", 0.9, "Figure 1 - Les couches d'un processus. Les flèches indiquent qui appelle qui ; les couches rouges sont celles où l'interrupteur lecture seule est appliqué."),
    ("table", ["Couche", "Fichiers", "Responsabilité"], [
        ["IHM", "`ui/*.py`, `widgets/*.py`", "Fenêtres, pages, tableaux d'appareils, boutons. N'appelle jamais Tango, n'attend jamais le réseau."],
        ["Scope", "`widgets/base.py`", "Par page : abonnements aux valeurs, activation / désactivation des commandes selon l'interrupteur, boîtes de confirmation."],
        ["Poller", "`tango_access/poller.py`", "Lecture en arrière-plan de chaque valeur abonnée ; les résultats reviennent au thread de la fenêtre par un signal Qt."],
        ["Gateway", "`tango_access/gateway.py`", "La porte unique : interrupteur lecture seule, groupes exclusifs (HU60 / HU256), journal des actions, journal des erreurs de lecture."],
        ["Backend", "`tango_access/backend_tango.py`, `backend_sim.py`", "PyTango (ou appareils fictifs) : proxys, délais, conversion de types, second verrou lecture seule."],
        ["Services", "`acquisition/`, `runtime/emergency.py`, `api/`", "Scans et positions en un clic, actions d'urgence, API HTTP et serveur MCP. Tous passent par la Gateway."],
        ["Données", "`data/interface.json`, `config/*.json`", "Ce qui existe (issu de COOX) et comment l'afficher (écrit à la main)."],
    ], [1, 2.1, 4]),
    ("h2", "Modèle de processus"),
    ("fig", "processes.png", 0.92, "Figure 2 - Les programmes de l'interface. Chacun a sa propre mémoire ; ils communiquent par Tango et par des fichiers."),
    ("table", ["Programme", "Lancé par", "Parle à Tango", "API locale"], [
        ["Panneau principal `ANTARES.pyw`", "double-clic, raccourci", "oui (sa Gateway et son Poller)", "127.0.0.1:8765"],
        ["Un panneau seul `apps/*.pyw`", "double-clic", "oui", "8765 si libre"],
        ["Acquisition `Data_Acquisition.pyw`", "double-clic ou le panneau principal", "oui (sa Gateway, son Poller, le moteur de scans)", "127.0.0.1:8766"],
        ["Data viewer `Data_Viewer.pyw`", "chaque fenêtre de scan", "**jamais** (lit seulement des fichiers de résultats)", "-"],
        ["Serveur MCP `python -m mcp_server`", "le client MCP (agent)", "oui, via `api/service.py`", "stdio"],
        ["ATKPanel, Jive, Astor (Java)", "boutons des panneaux", "directement (hors de ce programme)", "-"],
    ], [2.2, 1.7, 2.1, 1.2]),
    ("h2", "Arborescence des sources"),
    ("table", ["Dossier", "Contenu"], [
        ["`ui/`", "Fenêtres et pages : démarrage (`app.py`), classes de fenêtres (`windows.py`), panneaux (`pages.py`), vide, tendances, acquisition, Data viewer"],
        ["`widgets/`", "Briques : `Scope`, champs de valeur, pastilles d'état, champs Set, boutons STOP, tableau d'appareils, feuille de style"],
        ["`tango_access/`", "Le seul code qui parle au système de contrôle : Gateway, backends, poller, verrouillage, classement des erreurs"],
        ["`acquisition/`", "Moteur de scans, les cinq scans, positions en un clic, interface analyseur, données en direct pour le viewer"],
        ["`config/`", "Paramètres, layout, liste d'urgence, positions, textes de prise d'origine, noms d'acquisition, seuils de pression, corrections Tango"],
        ["`extract/`", "Lecteur des fichiers binaires COOX et générateur de `data/interface.json` (exécuté une fois)"],
        ["`api/`, `mcp_server/`", "API HTTP et serveur MCP pour les agents, référence générée `mcp_server/API.md`"],
        ["`runtime/`", "Garde anti-plantage, lanceur, instance unique, gestionnaire d'urgence, lanceurs ATK / Jive / Astor"],
        ["`tools/`, `tests/`", "Tests de connexion en lecture seule, test ATK, moniteur d'acquisition ; scripts de tests automatiques"],
        ["`stage_model/`", "Copie du cœur d'ANTARES-stage-alignment (schéma de la platine de l'enceinte principale)"],
    ], [1.3, 5]),
    ("h2", "Séquence de démarrage"),
    ("p", "Chaque lanceur (fichier `.pyw`, `main.py`, `apps/*.pyw`) aboutit à la même fonction, `ui/app.py: run()`. "
          "L'ordre compte : journalisation et garde anti-plantage d'abord, puis les paramètres, puis le contrôle "
          "d'instance unique, et seulement ensuite la Gateway, qui décide lecture seule ou non avant qu'aucune fenêtre "
          "n'existe."),
    ("code", "app_run", "ui/app.py (raccourci)"),

    # ------------------------------------------------------------------ 3
    ("h1", "Conception de l'interface"),
    ("h2", "Principes"),
    ("p", "La première version de l'interface Python recopiait les écrans COOX avec des positions absolues ; elle a été "
          "refusée par la ligne car des éléments se chevauchaient et les écrans étaient difficiles à lire. La conception "
          "actuelle garde toutes les fonctions COOX mais suit ces règles :"),
    ("ul", [
        "**Des fenêtres, pas d'onglets.** Chaque fonction est une fenêtre ouverte par un bouton. Une fenêtre ouverte depuis "
        "une autre est sa fille et se ferme avec elle.",
        "**Layouts Qt, jamais de coordonnées fixes.** Les pages sont des grilles et des cartes qui s'adaptent à la taille de "
        "la fenêtre et à la résolution de l'écran (mise à l'échelle haute densité activée).",
        "**Une ligne par device.** Nom, état, la valeur lue et, pour une consigne, un champ de saisie avec `Set`, puis les "
        "commandes et `ATK`. Toutes les valeurs lues ont la même largeur (120 px) et sont alignées à droite.",
        "**Noms des écrans COOX** (« V slits gap », « M1A ») ; le nom Tango est dans l'info-bulle.",
        "**Un seul STOP rouge par groupe,** plus grand que les autres boutons, au lieu d'un Stop par ligne.",
        "**Deux boutons d'urgence** (`STOP ALL MOTORS`, `CLOSE FRONT END`) à droite de la barre de titre de chaque fenêtre "
        "pouvant déplacer un moteur, et seulement là.",
        "**L'état du programme est toujours visible :** source des données (SIMULATION / hôte Tango), READ-ONLY ou CONTROL "
        "ENABLED, dans l'en-tête de chaque fenêtre.",
    ]),
    ("h2", "Panneau principal"),
    ("shot", "01_main_panel.png", 1.0, "Figure 3 - Panneau principal : carte de la ligne (de l'amont vers l'aval ; les vannes de secteur sont cliquables) et une carte par panneau. En-tête : source des données, état lecture seule, boutons d'urgence."),
    ("p", "La carte de la ligne montre les enceintes du front end jusqu'à l'enceinte expérimentale, avec les dessins "
          "repris de COOX, et les vannes de secteur entre elles, colorées selon leur état. Un clic sur une vanne ouvre une "
          "petite fenêtre Open / Close qui indique quelles deux enceintes elle relie ; un clic sur une enceinte ouvre le "
          "détail de son vide. Les cartes en dessous ouvrent les panneaux dans un ordre fixe. La barre d'état indique "
          "combien de valeurs sont lues et combien de connexions Tango sont conservées."),
    ("h2", "Un panneau est décrit en JSON"),
    ("p", "Un panneau n'est pas programmé écran par écran. `config/layout.json` liste les panneaux et, pour chacun, les "
          "groupes et les devices (jokers autorisés). Des options fixent le STOP du groupe, une fenêtre surgissante, des "
          "groupes en lecture seule, les attributs affichés, des images, des positions en un clic et des options "
          "exclusives (HU60 / HU256). Un device va dans le premier groupe qui le nomme ; un device ni placé ni exclu "
          "apparaît dans une fenêtre « Not classified yet » : rien de COOX ne peut être perdu sans qu'on le voie."),
    ("code", "layout_json", "config/layout.json (extrait)"),
    ("p", "L'arbre complet des fenêtres est écrit dans `docs/UI_TREE.md` par `python tools/print_tree.py`. Le panneau "
          "principal construit ses cartes à partir du même fichier :"),
    ("code", "panel_card", "ui/windows.py (extrait)"),
    ("h2", "Tableaux d'appareils et commandes"),
    ("shot", "06_chamber.png", 0.95, "Figure 4 - Main Chamber Positions : optiques à gauche, platine échantillon à droite. Un STOP par groupe ; valeur lue et nouvelle valeur + Set sur chaque ligne ; ATK juste après les boutons."),
    ("table", ["Widget", "Fichier", "Comportement"], [
        ["`StateChip`, `ValueField`, `PressureField`", "`widgets/indicators.py`", "Affichent état et valeurs ; textes longs abrégés avec la valeur complète en info-bulle ; pressions colorées selon les seuils et la qualité d'alarme Tango"],
        ["`SetEntry`", "`widgets/controls.py`", "Champ de saisie + Set à côté de la valeur lue. Entrée ou Set ouvre la boîte de confirmation (actuelle -> nouvelle)"],
        ["`CommandButton`", "`widgets/controls.py`", "Une commande Tango, après confirmation ; les commandes d'arrêt sont rouges et envoyées immédiatement"],
        ["`StopButton`", "`widgets/controls.py`", "L'unique STOP rouge d'un groupe : `StopAll` du groupe et `Stop` de ses devices, sans confirmation"],
        ["`AtkButton`", "`widgets/controls.py`", "Ouvre ATKPanel pour le device, en lecture seule (`-ro`) tant que le programme l'est"],
        ["`DeviceTable`", "`widgets/device_table.py`", "Plusieurs devices en une grille : colonnes alignées, une ligne par valeur"],
    ], [1.8, 1.6, 3.6]),
    ("h2", "Vide"),
    ("shot", "02_vacuum.png", 1.0, "Figure 5 - Synoptique du vide, d'après le « Vacuum Synoptic » de COOX : enceintes sur trois rangées, vannes entre elles, pompes et jauges avec pressions colorées."),
    ("p", "Le panneau du vide est organisé par enceinte, non par type d'appareil. Chaque boîte d'enceinte a la même "
          "hauteur ; « Details » ouvre une enceinte avec toutes ses vannes, pompes et jauges. Les couleurs de pression "
          "viennent de `config/vacuum.json` (vert sous `good_below`, jaune sous `warn_below`, rouge au-dessus), par "
          "device, par type ou par défaut ; la qualité d'alarme Tango compte aussi. COOX n'utilisait que la qualité "
          "d'alarme Tango ; les seuils numériques sont nouveaux et restent des valeurs de départ à ajuster par la ligne."),
    ("shot", "12_valve_dialog.png", 0.45, "Figure 6 - Fenêtre d'une vanne : les deux enceintes qu'elle relie, son état, Open et Close (chacun demande confirmation)."),
    ("h2", "Autres panneaux"),
    ("table", ["Panneau", "Contenu"], [
        ["Prep chamber sample stage", "Manipulateur PREVAC : dessins COOX des axes et des positions, X / Y / R1 / Z, positions en un clic (un axe à la fois, dans un ordre fixe)"],
        ["Undulator", "Valeurs machine (lecture seule), énergie de la ligne avec l'énergie du monochromateur à côté, onduleur utilisé (HU60 ou HU256 : un seul affiché et autorisé)"],
        ["Beamline optics", "Miroir M1 (température et refroidissement dans leurs propres fenêtres), fentes, miroirs de Wolter, monochromateur"],
        ["Main Chamber Positions", "Zone plate, OSA, capillaire, sténopé ; platine échantillon, platine piézo, température de l'échantillon ; schéma de la platine en direct"],
        ["Trend", "Une nouvelle fenêtre à chaque clic ; deux axes Y avec règles d'unité, log / linéaire, export CSV et JSON ; son propre thread de lecture"],
        ["Homing (personnel seulement)", "Un bouton par équipement : les instructions COOX mot pour mot, et les moteurs concernés"],
        ["Jive, Astor", "Les outils Java de SOLEIL, lancés en lecture seule tant que le programme l'est"],
    ], [1.7, 5]),
    ("shot", "03_prep.png", 0.85, "Figure 7 - Enceinte de préparation : les dessins PREVAC viennent du projet COOX ; les positions en un clic listent chaque mouvement et demandent avant de démarrer."),
    ("h2", "Acquisition et Data viewer"),
    ("p", "L'acquisition est un programme séparé avec sept cartes : Map/Cut, Photon Energy, SPEM, Focus, Beamline "
          "Alignment, liste de scans personnalisée et Data storage. Une seule des quatre mesures de l'analyseur peut être "
          "ouverte à la fois, afin que deux formulaires n'envoient jamais des réglages différents à l'analyseur. Les "
          "fenêtres de scan ne contiennent aucune donnée : chacune ouvre son propre Data viewer, un troisième programme "
          "qui lit seulement des fichiers."),
    ("shot", "21_acquisition_map_cut.png", 0.95, "Figure 8 - Fenêtre du scan Map/Cut : barre de commande, « Analyser now » (en direct), réglages de l'analyseur envoyés par le scan, platine actuelle et positions à mesurer."),
    ("shot", "30_viewer_map.png", 0.95, "Figure 9 - Data viewer : à droite la coupe 2D (angle x énergie cinétique) d'un point, qui se remplit pendant l'intégration ; à gauche la carte à énergie constante. Progression et journal en dessous."),

    # ------------------------------------------------------------------ 4
    ("h1", "Liaison entre l'interface et le code"),
    ("h2", "Le Scope : ce qu'une page donne à ses widgets"),
    ("p", "Chaque page (ou boîte de dialogue) possède un `Scope`. Les widgets ne détiennent jamais de référence vers "
          "Tango ; ils demandent à leur Scope de surveiller une valeur ou d'envoyer une action. Le Scope garde la liste "
          "de ses abonnements et de ses commandes, de sorte que tout ce qu'une page a lancé peut être terminé en un seul "
          "appel à la fermeture de la fenêtre."),
    ("code", "scope_subscribe", "widgets/base.py (raccourci)"),
    ("h2", "Chemin de lecture"),
    ("fig", "read_path.png", 0.92, "Figure 10 - Une valeur va de Tango à un widget sans que le thread de la fenêtre n'attende jamais le réseau."),
    ("p", "Les valeurs sont identifiées par une clé (`attr|device|attribut` ou `state|device`). Une boucle d'arrière-plan "
          "regroupe les clés abonnées par device et confie chaque device à un worker d'un pool de threads (8 par "
          "défaut). Un device n'est jamais lu deux fois en même temps, et un device en échec est laissé de côté pendant "
          "20 s (`retry_failed_after_s`) pour que quelques devices morts ne ralentissent pas les autres. Le résultat "
          "revient par un signal Qt, que Qt délivre dans le thread de la fenêtre ; seul ce thread touche aux widgets."),
    ("code", "poller", "tango_access/poller.py (raccourci)"),
    ("h2", "Chemin d'écriture"),
    ("fig", "write_path.png", 0.92, "Figure 11 - Une écriture passe une boîte de confirmation et deux verrous indépendants ; chaque refus est journalisé et rien n'est envoyé."),
    ("code", "scope_write", "widgets/base.py - Scope.write (raccourci)"),
    ("h2", "Les commandes suivent l'interrupteur lecture seule"),
    ("p", "Chaque widget capable d'agir s'enregistre auprès de son Scope. Quand l'interrupteur ou un groupe exclusif "
          "change, la Gateway prévient les Scopes, qui activent ou désactivent leurs commandes et mettent à jour "
          "l'info-bulle avec la raison. Un bouton désactivé n'est qu'un confort : si l'un passait quand même, la Gateway "
          "refuserait."),
    ("code", "register_control", "widgets/base.py (raccourci)"),
    ("h2", "Threads"),
    ("table", ["Thread", "Créé par", "Rôle"], [
        ["Thread de la fenêtre (Qt)", "`QApplication`", "Tous les widgets ; n'attend jamais Tango"],
        ["Boucle du Poller", "`Poller.__init__`", "Toutes les `poll_period_s` (2 s) : choisit les devices à lire, libère les connexions inactives"],
        ["Pool du Poller (8)", "`ThreadPoolExecutor`", "Lit les devices ; résultats envoyés par signal Qt"],
        ["Worker d'urgence", "`EmergencyManager`", "Sert la file à priorité ; envoie jusqu'à 16 commandes d'arrêt en parallèle"],
        ["Worker de scan", "`ScanManager` (acquisition seulement)", "Exécute un scan ou une liste ; événements vers la fenêtre par signal Qt"],
        ["Échantillonneur de tendance", "chaque `TrendWindow`", "Échantillonne les courbes de cette fenêtre ; arrêté à sa fermeture"],
        ["Serveur HTTP", "`api/http_server.py`", "Sert l'API locale ; passe par la même Gateway"],
    ], [1.6, 2.0, 3.6]),
    ("h2", "Ajouter une fonction : la liste de contrôle"),
    ("p", "Les parties étant séparées, ajouter une fonction touche toujours les mêmes endroits, dans cet ordre :"),
    ("ul", [
        "un device ou un groupe : `config/layout.json` seulement (puis `python tools/print_tree.py`) ;",
        "un nouveau type de widget : `widgets/`, enregistré auprès du Scope s'il agit ;",
        "la même fonction pour les agents : `api/service.py`, `api/http_server.py` et `mcp_server/server.py` (ajouter l'outil "
        "à `ACTING` s'il agit), puis `python -m mcp_server.catalog --write` ; `tests/test_catalog.py` échoue tant que la "
        "référence n'est pas à jour ;",
        "un contrôle dans le script de test correspondant.",
    ]),

    # ------------------------------------------------------------------ 5
    ("h1", "Maîtrise de la mémoire et des ressources"),
    ("h2", "Ne lire que ce qui est affiché"),
    ("fig", "memory.png", 0.95, "Figure 12 - Une fenêtre ne lit ses devices que lorsqu'elle est ouverte ; ses connexions Tango sont libérées une minute après sa fermeture."),
    ("p", "Le programme ne lit une valeur que lorsqu'une fenêtre l'affiche. Avec seulement le panneau principal ouvert, "
          "il lit les états des vannes de secteur de la carte de la ligne ; ouvrir le panneau du vide ajoute ses pompes "
          "et jauges ; le fermer les retire. La barre d'état du panneau principal affiche le décompte en direct : "
          "fenêtres, valeurs, devices, connexions."),
    ("h2", "Cycle de vie d'une fenêtre"),
    ("p", "Les fenêtres sont créées avec `WA_DeleteOnClose`, si bien que Qt libère les objets C++ à leur fermeture. "
          "Auparavant, la fenêtre ferme ses fenêtres filles et libère sa page : chaque abonnement et chaque écouteur de "
          "l'interrupteur de la page est retiré. Un test ouvre et ferme tous les panneaux 12 fois : le nombre de widgets "
          "et la mémoire du processus n'augmentent pas (113 widgets et 99 Mo avant comme après)."),
    ("code", "window_close", "ui/windows.py (raccourci)"),
    ("h2", "Connexions Tango"),
    ("p", "Le backend garde un `DeviceProxy` par device, créé à la première utilisation avec un délai de 3 s. À chaque "
          "cycle, le poller demande au backend d'abandonner les proxys des devices qu'aucune fenêtre ouverte n'affiche "
          "et qui n'ont pas servi depuis `release_connections_after_s` (60 s). Les configurations d'attributs et listes "
          "de commandes en cache de ces devices sont abandonnées en même temps."),
    ("code", "backend_proxy", "tango_access/backend_tango.py (raccourci)"),
    ("h2", "Données volumineuses : images de l'analyseur"),
    ("p", "L'image de l'analyseur MBS (`Image32`) fait 800 angles x 983 énergies, environ 3,1 Mo en float32, et elle est "
          "relue environ une fois par seconde pendant une acquisition. Elle ne passe jamais par du JSON ni par le thread "
          "de la fenêtre du programme de contrôle :"),
    ("ul", [
        "la coupe en cours d'intégration est écrite dans `scan_results/_live/frame.npy` (taille complète, écrasée) ;",
        "à la fin d'un point, la coupe est regroupée à au plus 200 x 500 (carte) ou 60 x 200 (SPEM), soit 0,4 Mo ou 48 ko, "
        "et écrite dans `cut_00012.npy` ; l'enregistrement de `live.jsonl` ne porte que le nom du fichier et les axes "
        "`[premier, pas, n]` ;",
        "les fichiers sont écrits sous un nom temporaire puis renommés : le viewer ne lit jamais un fichier à moitié écrit ;",
        "le programme de contrôle ne garde aucune image en mémoire ; le viewer applique le gamma par une table de 256 "
        "couleurs au lieu d'une seconde copie de l'image ; les percentiles de l'échelle de couleur utilisent au plus "
        "200 000 valeurs.",
    ]),
    ("code", "livedata", "acquisition/livedata.py (raccourci)"),
    ("h2", "Processus séparés et copie unique"),
    ("p", "Le panneau principal, l'acquisition et le Data viewer sont des processus séparés : le moteur de scans et les "
          "grands tableaux ne vivent que dans les programmes qui en ont besoin, et le système d'exploitation libère tout "
          "à la fermeture de l'un d'eux. Chaque programme ne tourne qu'une fois : un second lancement trouve le premier "
          "par un tube nommé local, le ramène au premier plan et se termine (sauf les fenêtres Trend)."),
    ("code", "single_instance", "runtime/single_instance.py (raccourci)"),

    # ------------------------------------------------------------------ 6
    ("h1", "Mode lecture seule et sécurité"),
    ("safe", "**État :** toute utilisation sur la vraie ligne s'est faite jusqu'ici en lecture seule. L'interrupteur lecture "
             "seule est actif par défaut et c'est la première chose vérifiée avant que quoi que ce soit puisse être "
             "envoyé. Cette section décrit comment il est appliqué."),
    ("h2", "L'interrupteur et ses paramètres"),
    ("table", ["Paramètre de config/settings.json", "Défaut", "Signification"], [
        ["`read_only`", "`true`", "Aucune commande, aucune écriture d'attribut, aucun scan réel, aucune commande d'urgence"],
        ["`allow_unlock_in_ui`", "`false`", "La case « Read-only » de l'en-tête ne peut pas être décochée"],
        ["`agent_control_enabled`", "`false`", "L'API HTTP et le serveur MCP peuvent lire et simuler (dry run), jamais agir"],
    ], [2.2, 0.8, 4]),
    ("code", "settings_json", "config/settings.json (clés principales ; commentaires ajoutés ici)"),
    ("p", "La ligne de commande ne peut qu'ajouter de la sécurité : `--read-only` force la lecture seule et interdit le "
          "déverrouillage, quoi que dise le fichier. `ANTARES_Tango_ReadOnly.pyw`, les outils de test en lecture seule et "
          "le moniteur d'acquisition l'utilisent toujours."),
    ("code", "settings_cli", "config/settings.py"),
    ("p", "Pour agir, il faut donc trois choses : `allow_unlock_in_ui: true` dans le fichier, l'opérateur qui décoche "
          "« Read-only » (une boîte d'avertissement demande confirmation en nommant la VRAIE ligne), puis une confirmation "
          "pour chaque action. Chaque nouveau démarrage repart en lecture seule."),
    ("h2", "Deux verrous indépendants"),
    ("p", "Le **verrou 1** est la Gateway : `command()`, `write_attribute()` et `emergency_command()` lèvent `ReadOnlyError` "
          "avant tout envoi. Le **verrou 2** est dans le backend Tango : il refuse de lui-même sauf si une fonction "
          "installée par la Gateway indique que les écritures sont permises. Un backend créé sans Gateway - un script de "
          "test, une session interactive - est donc en lecture seule par construction."),
    ("code", "gateway_guard", "tango_access/gateway.py (raccourci)"),
    ("code", "backend_guard", "tango_access/backend_tango.py (raccourci)"),
    ("h2", "Confirmations"),
    ("table", ["Action", "Confirmation", "Remarques"], [
        ["Modifier une valeur", "Toujours (réponse par défaut : Non)", "La boîte affiche le device, la valeur actuelle et la nouvelle"],
        ["Bouton de commande", "Toujours", "Sauf les commandes d'arrêt (Stop, Abort, EndRecording)"],
        ["STOP d'un groupe", "Aucune, envoi immédiat", "Termine d'abord une position en un clic en cours"],
        ["Position en un clic", "La boîte liste chaque mouvement (actuel -> cible)", "Un axe à la fois ; Carroussel demande aussi si la vanne manuelle est ouverte"],
        ["STOP ALL MOTORS", "Aucune, envoi immédiat", "18 commandes d'arrêt en parallèle"],
        ["CLOSE FRONT END", "Demandée une fois", "Le faisceau est coupé pour toute la ligne"],
        ["Quitter la lecture seule", "Boîte d'avertissement", "Seulement si `allow_unlock_in_ui` est vrai"],
        ["Lancer un scan", "La boîte liste tous les réglages", "« Settings complete: start » / « Go back » (par défaut)"],
    ], [1.6, 2.0, 3.2]),
    ("h2", "Traçabilité"),
    ("p", "Chaque tentative d'action est écrite dans `logs/actions.log` : `REFUSED` (par l'interrupteur, un verrouillage ou "
          "le verrou du backend), ou `SENT` suivi de `OK` ou `FAILED` avec la réponse de Tango ; les actions d'urgence sont "
          "marquées `EMERGENCY`. Chaque lecture en échec est écrite une fois dans `logs/tango_read_errors.log` (à nouveau "
          "seulement si la cause change), avec `RECOVERED` quand elle refonctionne. Les journaux tournent à 2 Mo."),
    ("code", "actions_log", "logs/actions.log"),
    ("h2", "Groupes exclusifs (HU60 / HU256)"),
    ("p", "L'onduleur n'est pas piloté par la ligne ; c'est la salle de contrôle qui le choisit. L'opérateur sélectionne "
          "l'onduleur utilisé dans le panneau Undulator ; la Gateway refuse alors toute commande et toute écriture vers "
          "l'autre, et ses widgets sont désactivés avec la raison en info-bulle. Le choix est conservé dans "
          "`config/state.json`. Les commandes d'urgence ignorent ce verrou (arrêter est toujours permis) mais pas "
          "l'interrupteur lecture seule."),
    ("h2", "Actions d'urgence"),
    ("p", "`CLOSE FRONT END` est prioritaire sur `STOP ALL MOTORS`, et les deux sur tout le reste du programme. Un worker "
          "unique sert une file à priorité ; avant l'envoi de la première commande, la position en un clic et le scan en "
          "cours dans ce processus sont terminés, pour qu'ils ne puissent pas envoyer un nouveau mouvement après l'arrêt. "
          "La liste des cibles est dans `config/emergency.json` ; le test en lecture seule vérifie que chaque commande "
          "cible existe sur son device."),
    ("code", "emergency", "runtime/emergency.py (raccourci)"),
    ("h2", "Ce que cette protection ne couvre pas"),
    ("safe", "Le mode lecture seule protège seulement contre **ce programme**. ATKPanel, Jive et Astor sont des programmes "
             "Java séparés qui parlent directement à Tango : le programme les ouvre avec leurs options de lecture seule "
             "(`-ro`, `-r`, `-db_ro`) tant qu'il est en lecture seule, mais ce qui y est fait n'est ni confirmé ni journalisé "
             "ici. COOX et les autres clients peuvent toujours écrire. **Une garantie indépendante nécessite le Tango Access "
             "Control (TAC) côté système de contrôle ; c'est une question pour le service informatique de SOLEIL "
             "(section 14).**"),

    # ------------------------------------------------------------------ 7
    ("h1", "Bas niveau : connexion à Tango"),
    ("h2", "Deux backends, une interface"),
    ("p", "La Gateway fonctionne avec tout objet qui offre les mêmes méthodes. `TangoBackend` utilise PyTango ; "
          "`SimBackend` construit des appareils fictifs à partir de `data/interface.json` (valeurs qui varient lentement, "
          "états qui changent après une commande). Le choix se fait par `\"backend\": \"tango\" | \"simulation\"` dans "
          "les paramètres ou `--tango` / `--simulate` sur la ligne de commande."),
    ("table", ["Méthode", "Utilisée pour"], [
        ["`read_state(device)`", "State et Status"],
        ["`read_attribute(device, attribute)`", "Valeur, consigne, qualité, unité, format, libellé, écriture possible, type"],
        ["`list_attributes`, `list_commands`, `read_property`", "Test en lecture seule, ATK, API"],
        ["`command(device, name, argument)`", "Commandes (verrou 2 à l'intérieur)"],
        ["`write_attribute(device, attribute, value)`", "Consignes (verrou 2 à l'intérieur)"],
        ["`release_idle(max_idle_s, keep)`", "Abandon des connexions inutilisées"],
        ["`ping`, `device_db_info`, `attribute_infos`, `command_infos`", "Test en lecture seule uniquement"],
    ], [2.6, 4]),
    ("h2", "Adresse de la base et proxys"),
    ("p", "Le dossier `TangoSetting` (copie de `\\\\deviceservers\\tango-root`) ne contient aucune adresse : comme les "
          "outils Java de SOLEIL, le programme utilise la variable `TANGO_HOST` du PC (sur le PC d'exploitation "
          "`tangodb:20001,tangodb:20002`, deux bases redondantes). Une valeur dans `settings.json` ou `--tango-host` la "
          "remplace. Sans aucune adresse, le programme le dit dans une boîte de message au lieu d'échouer en silence."),
    ("h2", "Lecture"),
    ("code", "read_attribute", "tango_access/backend_tango.py (raccourci)"),
    ("p", "Les valeurs sont converties en types Python simples (tableaux numpy en listes, `DevState` en texte), si bien que "
          "le même dictionnaire sert aux widgets, à l'API et au serveur MCP. Une valeur de qualité `INVALID` est affichée vide."),
    ("h2", "Écriture et conversion de types"),
    ("p", "L'opérateur saisit du texte ; Tango attend un type. Le backend lit la configuration de l'attribut (ou le type "
          "d'entrée de la commande) et convertit : booléen, entier (7,5 est refusé pour un entier), flottant, chaîne, "
          "énumération par libellé, tableaux sous la forme `1, 2.5, 4`. Une écriture vers un attribut que Tango déclare en "
          "lecture seule, une commande inconnue ou un argument manquant sont refusés **avant** tout envoi."),
    ("code", "convert", "tango_access/backend_tango.py (raccourci)"),
    ("h2", "Classement des erreurs"),
    ("p", "Les erreurs Tango sont classées par cause avec une indication (`tango_access/errors.py`), utilisée par le "
          "journal des erreurs de lecture, l'état des widgets et le test en lecture seule :"),
    ("code", "errors_categories", "tango_access/errors.py - causes et indications"),
    ("h2", "Encodage des unités (découvert sur le vrai système)"),
    ("p", "Les serveurs C++ de SOLEIL envoient des textes comme les unités `\u00b0`, `\u00b0C` et `\u00b5m` en latin-1. "
          "PyTango 10.3.2 décode les configurations d'attributs en UTF-8 strict, si bien que `get_attribute_config` "
          "échouait sur le PC d'exploitation. La correction consiste à fixer `ORBnativeCharCodeSet=UTF-8` avant "
          "l'import de `tango`, pour que omniORB convertisse les chaînes ; elle a été vérifiée sur le PC d'exploitation "
          "avec `tools/encoding_probe.py`. Une solution de repli (`_FallbackConfig`) reconstruit la configuration à "
          "partir d'une lecture si le problème réapparaît."),
    ("h2", "Corrections apprises du vrai système"),
    ("p", "Les fichiers COOX contiennent des noms que le vrai système n'a plus (attributs supprimés, attributs en lecture "
          "seule, commandes renommées, commandes qui exigent un argument). Ils sont listés dans "
          "`config/tango_corrections.json` et appliqués au chargement de `data/interface.json` : les données générées "
          "restent intactes et chaque correction est visible dans un seul fichier."),
    ("h2", "Outils de test en lecture seule"),
    ("code", "readonly_test", "Commandes de test (n'envoient rien)"),
    ("p", "Pour chaque device de l'interface et des scans, `tools/readonly_test.py` vérifie l'entrée dans la base, le ping, "
          "l'état, les attributs affichés, si les attributs modifiés sont inscriptibles dans Tango et si les commandes "
          "existent (y compris les cibles des boutons STOP et d'urgence). Il écrit un court `error_log` ne contenant que "
          "ce qui a échoué, regroupé par cause, plus des rapports complets en texte et JSON. Le 12 nov. 2026 : 206 devices "
          "testés, 177 entièrement corrects ; les autres sont des devices que l'interface n'utilise pas ou a retirés."),
    ("h2", "L'analyseur : un programme LabVIEW qui est un device Tango"),
    ("p", "L'analyseur MBS est piloté par le programme LabVIEW `GenAcqTE.vi`, construit avec le binding Tango de SOLEIL "
          "pour LabVIEW 2015 : il *est* le device Tango `i12-m-cx1/ex/mbs` (serveur `MBSAcquisition/I12-M`, interface "
          "`POGO/MBSAcquisition.xmi`, 62 attributs) et n'existe que pendant que le VI tourne. Les scans n'utilisent que "
          "les cinq méthodes d'`Analyser` ; l'implémentation est choisie dans `config/acquisition.json`. Comme le device "
          "n'a pas de machine d'états et accepte des écritures dans tout état, le côté Python refuse d'écrire tant qu'il "
          "est RUNNING, FAULT ou UNKNOWN, et vérifie le mode de lentille et l'énergie de passage par rapport aux listes "
          "de l'analyseur (`LMList`, `PEList`)."),
    ("code", "analyser", "acquisition/analyser.py (raccourci)"),

    # ------------------------------------------------------------------ 8
    ("h1", "Acquisition de données"),
    ("h2", "Scans"),
    ("table", ["Fenêtre de scan", "Origine COOX", "Ce qu'elle fait"], [
        ["Map/Cut", "Multi ARPES DeflX (`Multi_ARPES_DeflX.moml`)", "Pour chaque position d'échantillon et région d'énergie : pas en DeflX (une coupe, ou une carte)"],
        ["Photon Energy", "PhD", "Pas en énergie de la ligne ; coupe de l'analyseur à chaque énergie"],
        ["SPEM", "Image Acquisition (`SPEM.moml`)", "Image avec l'analyseur en mode fixe ; grossière (S-T x S-Z) ou fine (PI X x PI Y)"],
        ["Focus", "ZP OSA Alignment", "Zone plate (ZP S) ou capillaire (CAP S) en fonction de S-Z, PI X ou PI Y"],
        ["Beamline Alignment", "Scan M1A", "Pas en M1A ; deux photodiodes lues et tracées ; sans analyseur"],
        ["Liste de scans personnalisée", "-", "Une liste des mesures ci-dessus, exécutées dans l'ordre"],
        ["Test run", "View_MBS Start / Stop", "Une acquisition de la région choisie : sans mouvement, sans enregistrement"],
    ], [1.4, 2.1, 3.5]),
    ("p", "`acquisition/engine.py` exécute un scan ou une liste à la fois (démarrer, pause, reprendre, arrêter). Un scan "
          "n'agit qu'à travers un `ScanContext` qui passe par la Gateway : la lecture seule et les limites des moteurs "
          "(`motors.axes.<axe>.limits`) s'appliquent à chaque mouvement. Un **dry run** liste chaque action sans rien "
          "envoyer ; il fonctionne en lecture seule et c'est ainsi que les scans ont été testés."),
    ("h2", "Ordre d'enregistrement repris des séquences Passerelle"),
    ("p", "Les deux séquences COOX `SPEM.moml` et `Multi_ARPES_DeflX.moml` ont été lues. Les commandes d'enregistrement sont "
          "envoyées dans le même ordre : `expName`, `acqName`, `rootNode`, `StartRecording` ; par région `NewFile`, les "
          "réglages de l'analyseur, `mbsRegion`, `RecordDefaultList` ; à la fin `RecordPostAcqList`, `EndRecording`."),
    ("note", "**Différence ouverte avec COOX.** Dans COOX, les points sont faits par le ScanServer `i12-m-c00/ex/scan.1` avec "
             "des scans préconfigurés (`root/GS/FS/LineScan_FS_MBS_DeflX`, `root/GS/Microscopy/Img/Scan2D_MBS_vs_PIX_PIY`), "
             "qui transmet aussi chaque point au RecordingManager. Les scans Python déplacent les axes eux-mêmes, donc le "
             "fichier NeXus ne contiendrait pas chaque coupe. L'enregistrement reste désactivé tant que ce point n'est pas "
             "tranché (utiliser le ScanServer comme COOX, ou enregistrer une entrée par point)."),

    # ------------------------------------------------------------------ 9
    ("h1", "Interfaces pour agents : API HTTP et MCP"),
    ("p", "Le programme offre les mêmes fonctions à d'autres programmes et à des agents d'IA via `api/service.py`, utilisé "
          "par une API HTTP locale et par un serveur MCP. Ils suivent les conventions de l'ARPES viewer de la ligne (même "
          "fichier de protocole, `readOnlyHint` sur chaque outil, référence générée `mcp_server/API.md`)."),
    ("code", "service_rules", "api/service.py (raccourci)"),
    ("ul", [
        "L'API HTTP n'écoute que sur `127.0.0.1` (8765 panneau principal, 8766 acquisition). Chaque démarrage écrit un jeton "
        "aléatoire dans `~/.antares_supervision/agent_bridge_<programme>.json`, lisible par l'utilisateur seul ; chaque "
        "requête doit le porter dans `X-API-Token`.",
        "Le serveur MCP (`python -m mcp_server`) est un processus séparé sur stdio avec 34 outils ; les 10 qui agissent sont "
        "marqués `readOnlyHint: false`.",
        "Agir exige `read_only: false` **et** `agent_control_enabled: true`, puis passe encore par la Gateway.",
    ]),
    ("code", "mcp_config", "Configuration du client et appel HTTP"),

    # ------------------------------------------------------------------ 10
    ("h1", "Robustesse et déploiement"),
    ("h2", "Le programme ne doit pas planter facilement"),
    ("p", "Par défaut, PyQt5 termine le processus sur une exception non gérée dans un slot. La garde anti-plantage remplace "
          "les crochets d'exception du thread de la fenêtre et des threads de travail : l'erreur est journalisée et affichée "
          "dans la barre d'état, et le programme continue. Une fenêtre impossible à construire affiche un message au lieu "
          "de fermer le programme. Les plantages durs (erreurs de segmentation) sont écrits dans `logs/fatal.log` par "
          "`faulthandler`. Rien de tout cela n'envoie quoi que ce soit à la ligne : le programme n'envoie jamais de "
          "commande quand il s'arrête, qu'il soit fermé, planté ou tué."),
    ("code", "crash_guard", "runtime/crash_guard.py (raccourci)"),
    ("h2", "Lanceurs par double-clic"),
    ("code", "pyw", "ANTARES.pyw et runtime/launcher.py (raccourci)"),
    ("h2", "Installation sur le PC d'exploitation"),
    ("ul", [
        "Python 3.14.7, PyQt5, PyTango 10.3.2 et numpy ont été installés depuis un kit hors ligne ; `python` n'est pas dans le PATH.",
        "`Setup_Python.bat` (exécuté une fois) trouve `python.exe` ou le demande, écrit `python_path.txt`, vérifie les "
        "paquets, crée des raccourcis qui lancent les fichiers `.pyw` avec `pythonw.exe` et, seulement sur demande, associe "
        "`.pyw` pour l'utilisateur courant (HKCU).",
        "Java 8 (32 bits, dans le PATH) exécute ATKPanel, Jive et Astor depuis TangoRoot 26.4.2.",
        "Le PC doit résoudre les noms d'hôte des serveurs de devices et atteindre leurs ports, pas seulement la base.",
    ]),
    ("h2", "Fichiers journaux"),
    ("table", ["Fichier", "Contenu"], [
        ["`logs/app.log`, `app_<programme>.log`", "Journal du programme (démarrage, arrêt, erreurs) ; stdout / stderr de `pythonw`"],
        ["`logs/actions.log`", "Chaque tentative d'action : REFUSED / SENT / OK / FAILED / EMERGENCY"],
        ["`logs/tango_read_errors.log`", "Lectures en échec, une fois par cause, et leur rétablissement"],
        ["`logs/fatal.log`", "Plantages durs (faulthandler)"],
        ["`logs/startup_error.log`", "Un démarrage qui a échoué avant que la fenêtre n'existe"],
        ["`logs/tango_test/`, `atk_test/`, `acquisition_test/`, `acquisition_monitor/`", "Rapports des tests en lecture seule"],
    ], [2.6, 4]),

    # ------------------------------------------------------------------ 11
    ("h1", "Comparaison avec COOX et améliorations"),
    ("h2", "Organisation du projet COOX"),
    ("p", "Vu à travers ses fichiers, le projet COOX est une application de supervision en Java. Les *instances* "
          "d'équipement (p. ex. `C01_Valve_Vu0`, modèle `res_met_BL_Valve`, `DeviceName=i12-m-c01/vi/vs.1`) sont dans le "
          "fichier moteur ; les *vues* placent des *visuels* (`.cbvi`) à des positions absolues ; chaque visuel relie des "
          "propriétés du modèle aux propriétés d'un *bean* Java (p. ex. `tangowidget.device.DeviceStateButton`) qui parle à "
          "Tango. Le comportement est ajouté par des blocs de script Java, des expressions et des portes logiques, et les "
          "séquences (scans, prises d'origine, positions prédéfinies) sont des workflows Passerelle. Les niveaux d'accès "
          "des utilisateurs sont gérés par des calques et des widgets dédiés."),
    ("fig", "extraction.png", 0.95, "Figure 13 - L'extraction unique : la chaîne instance -> visuel -> bean donne à chaque widget COOX son device Tango."),
    ("code", "build_model", "extract/build_model.py - la chaîne décodée"),
    ("code", "coox_binary", "extract/coox_binary.py - lecteur du format non documenté (raccourci)"),
    ("h2", "Comparaison point par point"),
    ("table", ["Aspect", "Projet COOX", "Version Python"], [
        ["Format des sources", "Fichiers binaires d'un éditeur graphique, non documentés ; modifications difficiles à relire", "Texte Python et JSON ; lisible, comparable ligne à ligne, versionnable"],
        ["Mise en page", "Positions absolues par écran", "Layouts Qt construits à partir de `config/layout.json` ; s'adaptent à la taille de la fenêtre et à la résolution"],
        ["Noms des devices", "Chaîne instance -> visuel -> bean ; 161 widgets n'obtiennent leur device qu'à l'exécution", "Noms explicites en JSON ; les devices non placés sont listés dans « Not classified yet »"],
        ["Lecture", "Les écrans et widgets gèrent leur propre lecture", "Un poller par programme ; seules les fenêtres ouvertes sont lues ; connexions inactives libérées après 60 s"],
        ["Protection", "Niveaux d'accès (« Restricted write », calques personnel / admin)", "Lecture seule par défaut, deux verrous indépendants, confirmation de chaque écriture, journal"],
        ["Urgence", "Boutons Stop sur les écrans", "STOP ALL MOTORS et CLOSE FRONT END dans chaque fenêtre de moteurs, avec priorité et envoi en parallèle"],
        ["Couleurs de pression", "Qualité d'alarme Tango seulement", "Seuils par device / type plus la qualité d'alarme Tango"],
        ["Scans", "Séquences Passerelle + ScanServer", "Scans pas à pas en Python avec dry run ; ScanServer pas encore utilisé (section 8)"],
        ["Affichage des données", "Visualiseurs de scan dans les écrans", "Programme Data viewer séparé, fichiers seulement, coupes 2D regroupées"],
        ["Isolation", "Une seule application", "Panneau principal, acquisition et Data viewer sont des processus séparés"],
        ["Erreurs", "-", "Garde anti-plantage, causes d'erreur avec indications, journal des erreurs de lecture"],
        ["Tests", "Sur la ligne", "Backend de simulation ; 211 contrôles automatiques hors écran ; outils de test en lecture seule pour le vrai système"],
        ["Automatisation", "-", "API HTTP locale avec jeton, serveur MCP pour agents, référence générée"],
        ["Déploiement", "Runtime COOX sur le PC de la ligne", "Python + 4 paquets ; double-clic sur `.pyw` ; le dossier peut être copié"],
    ], [1.3, 2.6, 3.1]),
    ("h2", "Principales améliorations"),
    ("ul", [
        "**Sécurité rendue explicite :** une porte vers Tango, un interrupteur actif à chaque démarrage, un second verrou "
        "dans le backend, des confirmations avec valeur actuelle et nouvelle, et une ligne de journal par tentative.",
        "**Charge réduite sur le système de contrôle :** les valeurs ne sont lues que pour les fenêtres ouvertes, dans un "
        "pool de threads borné, les devices morts sont laissés de côté 20 s et les connexions inactives libérées.",
        "**Réactivité :** le thread de la fenêtre n'attend jamais le réseau ; un device mort ne peut pas figer une fenêtre.",
        "**Clarté pour les opérateurs :** une ligne par device, valeurs alignées, noms COOX, un STOP par groupe, les boutons "
        "d'urgence toujours au même endroit, l'état du programme toujours visible.",
        "**Maintenabilité :** modifier ce qu'affiche un panneau est une édition JSON ; les corrections du vrai système sont "
        "dans un seul fichier ; l'arbre complet est régénéré dans `docs/UI_TREE.md`.",
        "**Diagnostic :** les outils de test en lecture seule classent chaque échec (mauvais nom, serveur arrêté, réseau, "
        "délai...) et disent quoi faire.",
    ]),

    # ------------------------------------------------------------------ 12
    ("h1", "Correspondance de chaque fonction avec COOX"),
    ("h2", "Panneaux et écrans"),
    ("table", ["Fonction Python", "Code", "Équivalent COOX"], [
        ["Panneau principal : carte de la ligne et cartes", "`ui/windows.py`, `ui/synoptic.py`", "Écran principal COOX et navigation (`view.nav`) ; dessins des enceintes du projet"],
        ["Synoptique du vide", "`ui/vacuum.py` (`VacuumPage`)", "Écran « Vacuum Synoptic » (disposition, rangées, positions des vannes)"],
        ["Détail d'une enceinte", "`ui/vacuum.py` (`ChamberPage`)", "Écrans de vide de chaque enceinte"],
        ["Fenêtre de vanne (Open / Close, enceintes reliées)", "`ui/vacuum.py` (`ValveDialog`)", "Boutons de vanne (`res_met_BL_Valve`, bean `DeviceStateButton`) ; connexions lues dans le synoptique"],
        ["Platine de l'enceinte de préparation", "`ui/pages.py`, `config/presets.json`", "`DevicesManipulatorPREVAC.view`, dessins PREVAC ; séquences de positions prédéfinies (GoTo...)"],
        ["Onduleur, énergie de la ligne", "`config/layout.json` (`source`)", "Écrans source / onduleur (HU60, HU256), barre d'énergie Beamline / Mono"],
        ["Optique de la ligne", "`config/layout.json` (`optics`)", "Écrans M1, fentes, Wolter et monochromateur (`MonoFunctions.view`...)"],
        ["Main Chamber Positions", "`config/layout.json` (`chamber`)", "Écrans échantillon, ZP / OSA, capillaire et sténopé"],
        ["Schéma de la platine", "`ui/stage_schematic.py`, `stage_model/`", "Nouveau (issu du projet ANTARES-stage-alignment)"],
        ["Trend", "`ui/trend.py`", "Boutons « ATK Trend » et graphiques d'attributs"],
        ["Homing (personnel seulement)", "`config/homing.json`, `ui/pages.py`", "Écrans de prise d'origine (`HomingPrevacManipulator.view`, `Manual_Homing_*`...), texte copié mot pour mot ; « List of devices to init »"],
        ["Map/Cut, Photon Energy, SPEM, Focus, Beamline Alignment", "`acquisition/scans.py`, `ui/scan_page.py`", "Multi ARPES DeflX, PhD, Image Acquisition, ZP OSA Alignment, scan M1A (écrans Passerelle)"],
        ["Test run", "`ui/scan_page.py`", "`View_MBS` Start / Stop"],
        ["Data storage", "`ui/acquisition.py` (`RecordingPage`)", "Fenêtre Data Storage (`storage/management/recordingmanager.1`)"],
        ["Data viewer", "`ui/viewer.py`, `ui/imageview.py`", "Visualiseurs de scan (`Scan2DViewer`, graphiques de spectres)"],
        ["Jive, Astor", "`runtime/tango_tools.py`", "Boutons de programmes du poste dans les écrans COOX"],
    ], [2.2, 2.0, 3.0]),
    ("h2", "Widgets et mécanismes"),
    ("table", ["Python", "COOX"], [
        ["`SetEntry` : valeur lue + nouvelle valeur + Set, avec confirmation", "Composants `AttributeWrite` « saisie + Go »"],
        ["`StateChip`, `ValueField`", "Beans d'état et d'attribut de `tangowidget`"],
        ["`PressureField` avec seuils", "Champs de pression avec `alarmEnabled = true` (qualité d'alarme Tango)"],
        ["`StopButton` (un par groupe)", "`StopAll` du state composer et boutons Stop de chaque ligne"],
        ["`AtkButton`", "Boutons ATK"],
        ["Groupe exclusif HU60 / HU256 dans la Gateway", "Fonctions HU60 et HU256 des écrans source (le verrou lui-même est nouveau)"],
        ["Interrupteur lecture seule + confirmations", "Niveaux d'accès (`OpenCloseAccessToUser`, « Restricted write »)"],
        ["Positions en un clic, un axe à la fois", "Séquences Passerelle de positions prédéfinies"],
        ["Noms dans `layout.json` `labels`", "Textes écrits à côté des widgets (chaînes multilingues)"],
    ], [3.2, 3.2]),
    ("h2", "Non porté (pour l'instant)"),
    ("table", ["Fonction COOX", "Taille", "Remarque"], [
        ["Prise d'origine automatique et autres séquences Passerelle", "environ 30 écrans", "Textes et moteurs de prise d'origine disponibles ; les séquences non"],
        ["Mouvements relatifs (boutons de pas)", "332 champs pilotés par script", "Probablement nécessaire"],
        ["Scans pilotés par le ScanServer", "-", "Nécessaire avant l'enregistrement NeXus"],
        ["Images de caméra en direct", "20 widgets", "Les écrans caméra n'affichent que des valeurs"],
        ["Niveaux d'accès, verrouillages pilotés par script", "-", "Remplacés par la lecture seule ; à décider"],
        ["Écrans d'aide sans device", "27 écrans", "Contiennent des valeurs d'exploitation utiles"],
        ["Widgets dont le device est fixé à l'exécution", "161", "Au cas par cas"],
    ], [2.6, 1.4, 2.8]),

    # ------------------------------------------------------------------ 13
    ("h1", "Vérification et tests"),
    ("table", ["Script / outil", "Contrôles", "Ce qu'il prouve"], [
        ["`tests/test_ui_panels.py`", "81", "Chaque fenêtre s'ouvre ; lectures libérées à la fermeture ; le parent ferme ses filles ; mémoire stable sur 12 cycles ; règles de mise en page de la ligne"],
        ["`tests/test_viewer.py`", "28", "Viewer avec scans Map, hv, SPEM simulés et images en taille réelle ; clics, échelle de couleur, résultats sauvegardés, coupe via l'API"],
        ["`tests/test_presets_interlock.py`", "43", "Layout, verrou HU60 / HU256, positions en un clic, urgence (refus en lecture seule, priorité, interruption), règles des agents"],
        ["`tests/test_tango_backend.py`", "49", "PyTango réel avec devices locaux : lecture, écriture, commandes, conversion, les deux verrous"],
        ["`tests/test_catalog.py`", "10", "Protocole MCP et concordance de `API.md` avec le code"],
        ["`tools/readonly_test.py`", "-", "Vrai système, lecture seule : noms, serveurs, attributs, écriture possible, commandes"],
        ["`tools/atk_test.py`", "-", "TANGO_HOST, jars TangoRoot, Java, port de la base ; ATKPanel / Jive / Astor lancés en lecture seule"],
        ["`tools/acquisition_monitor.py`", "-", "Suit en lecture seule une mesure COOX en cours et alimente le Data viewer"],
    ], [2.2, 0.6, 4.2]),
    ("p", "Les captures de ce document sont produites par `python tests/test_ui_panels.py --shots` et "
          "`python tests/test_viewer.py --shots` (sous Windows, avec `QT_QPA_PLATFORM=offscreen` et "
          "`QT_QPA_FONTDIR=C:\\Windows\\Fonts`)."),

    # ------------------------------------------------------------------ 14
    ("h1", "Points ouverts et questions pour le service informatique"),
    ("h2", "Prochaines étapes sur la ligne"),
    ("ul", [
        "Observer le nouveau Data viewer pendant une mesure COOX (`Tests_done\\Run_Acquisition_Monitor.bat`).",
        "Autoriser l'écriture pas à pas : une écriture sans risque, un petit mouvement de moteur, un STOP de groupe, puis les actions d'urgence.",
        "Première acquisition MBS lancée par ce programme (écrire `NoScans`, puis un court test run).",
        "Décider comment les points sont faits (ScanServer comme COOX, ou un enregistrement par point) avant d'activer l'enregistrement.",
        "Vérifier sur la ligne : cibles des positions en un clic, liste d'urgence, seuils de pression, commande de polarisation.",
    ]),
    ("h2", "Questions pour le service informatique"),
    ("table", ["Sujet", "Question"], [
        ["Tango Access Control", "Le TAC peut-il donner à ce PC / cet utilisateur un profil en lecture seule, pour que la protection ne repose pas sur ce seul programme ?"],
        ["ScanServer", "Piloter depuis Python les scans préconfigurés de `i12-m-c00/ex/scan.1` est-il supporté (attributs / commandes de PreConfiguredScan) ?"],
        ["Enregistrement", "Les `recordingDevices` du RecordingManager incluent-ils `i12-m-cx1/ex/mbs` (Image32) pour un scan pas à pas ?"],
        ["Déploiement", "Méthode préférée pour installer et mettre à jour Python et les paquets sur les PC de ligne (kit hors ligne jusqu'ici) ; où héberger le code (Git)"],
        ["Encodage", "`ORBnativeCharCodeSet=UTF-8` est-il le réglage recommandé pour PyTango 10 avec les serveurs C++ de SOLEIL ?"],
        ["Ports locaux", "Les ports locaux 8765 / 8766 sur 127.0.0.1 sont-ils acceptables sur les PC de ligne ?"],
    ], [1.5, 5]),

    # ------------------------------------------------------------------ A
    ("h1", "Annexe : fichiers de configuration et commandes"),
    ("table", ["Fichier", "Rôle"], [
        ["`config/settings.json`", "Backend, hôte Tango, interrupteur lecture seule, déverrouillage, contrôle par agents, API, période de lecture, délais, libération des connexions"],
        ["`config/layout.json`", "Panneaux, groupes, devices, STOP de chaque groupe, fenêtres surgissantes, noms, devices exclus"],
        ["`config/emergency.json`", "Commande de fermeture du front end, liste des commandes d'arrêt, confirmation par action"],
        ["`config/presets.json`", "Positions en un clic : axes, cibles, ordre, question avant de démarrer"],
        ["`config/vacuum.json`", "Seuils et couleurs de pression"],
        ["`config/acquisition.json`", "Noms utilisés par les scans, limites des moteurs, analyseur, enregistrement, tailles des données en direct"],
        ["`config/homing.json`", "Instructions de prise d'origine copiées de COOX"],
        ["`config/tango_corrections.json`", "Corrections trouvées sur le vrai système"],
        ["`data/interface.json`", "Généré depuis COOX : secteurs, équipements, devices, écrans, images"],
    ], [2.2, 4.6]),
    ("code", "python main.py --simulate                      # main panel with fake devices\n"
             "python main.py --module vacuum --tango --read-only\n"
             "python tests/test_ui_panels.py --shots         # tests + screenshots\n"
             "python tools/print_tree.py                     # docs/UI_TREE.md\n"
             "python tools/readonly_test.py                  # real system, sends nothing\n"
             "python -m mcp_server.catalog --write           # regenerate mcp_server/API.md\n"
             "python -m extract.build_model D:\\AntaresSupervision\\COOXVersion",
     "Commandes utiles"),
]
