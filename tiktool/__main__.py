"""Point d'entrée : `python -m tiktool`.

  python -m tiktool                    lance l'interface web (ordinateur)
  python -m tiktool --mobile           l'ouvre aussi aux téléphones du même Wi-Fi
  python -m tiktool analyze --video URL --profile pseudo   analyse en ligne de commande
"""

from __future__ import annotations

import argparse
import json
import socket
import sys

from colorama import Fore, Style


def _lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 80))  # adresse de test : aucun paquet n'est envoyé
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def _print_result(result: dict) -> None:
    from .service import PROFILE_METRICS, VIDEO_METRICS
    from .web import fmt_full

    for key, metrics, title in (("video", VIDEO_METRICS, "Vidéo"),
                                ("profile", PROFILE_METRICS, "Profil")):
        section = result.get(key)
        if not section:
            continue
        print(f"\n{Fore.CYAN}{title} : {section.get('url')}{Style.RESET_ALL}")
        if section.get("title"):
            print(f"  Titre : {section['title']}")
        if section.get("author_name") or section.get("display_name"):
            print(f"  Auteur : {section.get('author_name') or section.get('display_name')}")
        stats = section.get("stats")
        for name, label in metrics:
            value = fmt_full(stats.get(name)) if stats else "non disponible"
            print(f"  {label:<14} {value}")
    for note in result["notes"]:
        print(f"{Fore.YELLOW}i {note}{Style.RESET_ALL}")
    for error in result["errors"]:
        print(f"{Fore.RED}x {error}{Style.RESET_ALL}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tiktool", description="Statistiques TikTok personnelles.")
    parser.add_argument("--config", default="config.json", help="fichier de configuration JSON")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="lancer l'interface web (par défaut)")
    for p in (parser, serve):
        p.add_argument("--host", help="adresse d'écoute (défaut : réglages)")
        p.add_argument("--port", type=int, help="port (défaut : réglages)")
        p.add_argument("--mobile", action="store_true",
                       help="écouter sur le réseau local pour y accéder depuis un téléphone")
        p.add_argument("--debug", action="store_true", help="mode développement Flask")

    analyze = sub.add_parser("analyze", help="analyser depuis le terminal")
    analyze.add_argument("--video", default="", help="lien de la vidéo TikTok")
    analyze.add_argument("--profile", default="", help="profil TikTok (@pseudo)")
    analyze.add_argument("--json", action="store_true", help="sortie JSON brute")

    args = parser.parse_args(argv)

    from .errors import TiktoolError
    from .web import create_app

    try:
        app = create_app(args.config)
    except TiktoolError as exc:
        print(f"{Fore.RED}{exc.message}{Style.RESET_ALL}", file=sys.stderr)
        return 2

    if args.command == "analyze":
        try:
            result = app.extensions["tiktool"]["analyzer"].analyze(args.video, args.profile)
        except TiktoolError as exc:
            print(f"{Fore.RED}{exc.message}{Style.RESET_ALL}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            _print_result(result)
        return 1 if result["errors"] else 0

    values = app.extensions["tiktool"]["config"].values
    host = "0.0.0.0" if args.mobile else (args.host or values["host"])
    port = args.port or values["port"]
    print(f"{Fore.GREEN}TikTool démarré : http://127.0.0.1:{port}{Style.RESET_ALL}")
    if host == "0.0.0.0":
        print(f"{Fore.CYAN}Sur ton téléphone (même Wi-Fi) : http://{_lan_ip()}:{port}{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}Attention : toute personne sur ce réseau peut ouvrir l'outil. "
              f"Utilise-le seulement sur un Wi-Fi de confiance.{Style.RESET_ALL}")
    print("Ctrl+C pour arrêter.")
    app.run(host=host, port=port, debug=args.debug)
    return 0


if __name__ == "__main__":
    sys.exit(main())
