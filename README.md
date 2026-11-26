# Rclone Sync GUI

**Français** · [English](#english)

Interface graphique **non officielle** pour [rclone](https://rclone.org/), pensée pour sauvegarder un dossier vers **Proton Drive** (ou tout autre remote rclone) sans retenir la ligne de commande.

> Ce projet n'est ni affilié à Proton, ni approuvé par Proton. « Proton Drive » est une marque de Proton AG.

<!-- Ajoutez ici une capture d'écran : ![Fenêtre principale](docs/capture.png) -->

## Fonctions

- **Transfert vers le Cloud** en mode **COPY** (n'efface rien) ou **SYNC** (miroir exact).
- **Simulation** (`--dry-run`) : rclone indique ce qu'il ferait sans rien modifier. Elle est cochée automatiquement quand on choisit SYNC.
- **Plafond de suppressions** (`--max-delete`) pour un SYNC réel : si trop de fichiers allaient être supprimés, rclone s'arrête.
- **Validation de la destination** : un dossier vide, `.`, `..` ou un chemin absolu est refusé, pour qu'un SYNC ne vise jamais la racine du Cloud.
- **Dossier racine du Cloud modifiable**, mémorisé entre deux lancements ; la liste des sous-dossiers est lue sur le Cloud.
- **Barre de progression** en pourcentage, avec vitesse et durée restante.
- **Montage optionnel** du Cloud (`rclone mount`) et configuration de rclone depuis la fenêtre.
- **Interface bilingue français / anglais** : sélecteur dans la fenêtre, langue mémorisée entre les lancements.
- Alertes de fin de transfert **non bloquantes**, journal limité en taille.

## Prérequis

- Linux (développé sous EndeavourOS).
- [rclone](https://rclone.org/install/) installé et accessible dans le `PATH`.
- Un **remote rclone déjà configuré** (par exemple `protondrive`). Pour Proton Drive, la documentation de rclone indique que les clés de chiffrement doivent avoir été créées par une première connexion normale depuis le navigateur ; l'authentification à deux facteurs est prise en charge.
- Python 3.10 ou plus récent. Développé et utilisé avec Python 3.14 et PySide6 6.12.

## Installation

### Méthode simple : paquets du système (pas de venv)

Le programme n'a besoin que de `rclone` et de `PySide6`. Quand ta distribution les fournit, installe-les puis lance directement le script :

```bash
# Arch Linux / EndeavourOS
sudo pacman -S rclone pyside6

# Fedora
sudo dnf install rclone python3-pyside6
```

```bash
git clone https://github.com/gorphex/proton-rclone-gui.git
cd proton-rclone-gui
python3 proton_rclone_gui.py
```

Sur Debian/Ubuntu, PySide6 n'est pas toujours disponible dans les dépôts : utilise alors la méthode suivante.

### Méthode universelle : environnement virtuel (venv)

```bash
git clone https://github.com/gorphex/proton-rclone-gui.git
cd proton-rclone-gui
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python proton_rclone_gui.py
```

Les distributions récentes bloquent `pip` global (PEP 668) : le venv est là pour ça, il évite de casser les paquets Python du système. Si Python affiche `ModuleNotFoundError: No module named 'PySide6'`, c'est que PySide6 n'est pas installé pour l'interpréteur utilisé : installe le paquet système ou active le venv avant de lancer.

### Langue

Au premier lancement, la langue suit celle du système (français si le système est francophone, anglais sinon). Le sélecteur **Langue** en haut de la fenêtre permet de changer ; un redémarrage est demandé pour appliquer le choix à toute l'interface.

Les textes source sont en français dans le script. L'anglais est dans `locales/en/LC_MESSAGES/proton_rclone_gui.po`, compilé en `.mo` avec :

```bash
msgfmt -o locales/en/LC_MESSAGES/proton_rclone_gui.mo \
       locales/en/LC_MESSAGES/proton_rclone_gui.po
```

### Binaire prêt à l'emploi

Un exécutable Linux x86_64 peut être fourni dans les [releases GitHub](https://github.com/gorphex/proton-rclone-gui/releases) **par facilité d'emploi** : il évite d'installer Python et PySide6, mais **rclone doit rester installé** et configuré.

> ⚠️ Le binaire est fourni à titre de commodité, sans garantie : la source reste la référence. Vérifiez la version indiquée dans la release et testez sur des données non critiques.

Lorsque la demande est là, un **commit et un tag dédiés sont créés pour chaque version** publiée.

## Utilisation

1. Choisissez le **remote** rclone (bouton « Actualiser » pour recharger la liste).
2. Indiquez la **racine Cloud** : le dossier du Cloud qui contient vos sauvegardes. Il doit déjà exister.
3. Choisissez le **dossier source** local et le **sous-dossier cible**.
4. Laissez **COPY** pour une première utilisation. Avec **SYNC**, lancez d'abord la simulation et lisez le journal.
5. Lancez le transfert.

## Avertissements

- **Le mode SYNC peut supprimer des fichiers du Cloud.** Utilisez toujours la simulation d'abord et gardez un plafond de suppressions raisonnable.
- Le backend Proton Drive de rclone est en **bêta** et repose sur une API non documentée publiquement : un changement côté Proton peut le casser.
- L'application **ne gère aucun mot de passe** : l'identification se fait dans la configuration de rclone.
- Logiciel fourni **sans aucune garantie** (voir la licence). Testez sur des données non critiques.

## Contribuer

Les rapports de bogues et les propositions sont les bienvenus via les *issues* GitHub. Merci d'indiquer votre distribution, la version de rclone (`rclone version`) et la version de PySide6.

## Licence

GNU GPL version 3 ou ultérieure. Voir le fichier [LICENSE](LICENSE).

## Soutien

<!-- À compléter si vous le souhaitez : lien GitHub Sponsors, Ko-fi, etc. -->

Ce projet a été développé avec l'aide d'outils d'intelligence artificielle, puis relu et testé par son auteur.

---

# English

Unofficial graphical front end for [rclone](https://rclone.org/), built to back up a folder to **Proton Drive** (or any other rclone remote) without memorising the command line.

> This project is not affiliated with or endorsed by Proton. "Proton Drive" is a trademark of Proton AG.

## Features

- **Transfer to the cloud** in **COPY** mode (deletes nothing) or **SYNC** mode (exact mirror).
- **Simulation** (`--dry-run`): rclone reports what it would do without changing anything. It is ticked automatically when SYNC is selected.
- **Deletion limit** (`--max-delete`) for a real SYNC: rclone stops if too many files would be deleted.
- **Destination checks**: an empty name, `.`, `..` or an absolute path is refused, so a SYNC can never target the root of the cloud.
- **Editable cloud root folder**, remembered between launches; the list of sub-folders is read from the cloud.
- **Percentage progress bar** with speed and remaining time.
- **Optional mount** of the cloud (`rclone mount`) and rclone configuration from the window.
- **Bilingual French/English interface**: selector in the window, language remembered between launches.
- **Non-blocking** end-of-transfer alerts; size-limited log.

## Requirements

- Linux (developed on EndeavourOS).
- [rclone](https://rclone.org/install/) installed and available in `PATH`.
- An **already configured rclone remote** (for example `protondrive`). For Proton Drive, rclone's documentation states that the encryption keys must already have been generated by a regular browser login; two-factor authentication is supported.
- Python 3.10 or newer. Developed and used with Python 3.14 and PySide6 6.12.

## Installation

### Easy way: system packages (no venv)

The program only needs `rclone` and `PySide6`. When your distribution provides them, install them and run the script directly:

```bash
# Arch Linux / EndeavourOS
sudo pacman -S rclone pyside6

# Fedora
sudo dnf install rclone python3-pyside6
```

```bash
git clone https://github.com/gorphex/proton-rclone-gui.git
cd proton-rclone-gui
python3 proton_rclone_gui.py
```

On Debian/Ubuntu, PySide6 is not always available in the repositories: use the method below instead.

### Universal way: virtual environment (venv)

```bash
git clone https://github.com/gorphex/proton-rclone-gui.git
cd proton-rclone-gui
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python proton_rclone_gui.py
```

Recent distributions block global `pip` (PEP 668): that is what the venv is for; it avoids breaking system Python packages. If Python reports `ModuleNotFoundError: No module named 'PySide6'`, PySide6 is missing for the interpreter in use: install the system package or activate the venv before launching.

### Language

On first launch, the language follows the system (French on a French system, English otherwise). The **Language** selector at the top of the window changes it; a restart is requested to apply it to the whole interface.

Source strings are French in the script. English lives in `locales/en/LC_MESSAGES/proton_rclone_gui.po`, compiled to `.mo` with:

```bash
msgfmt -o locales/en/LC_MESSAGES/proton_rclone_gui.mo \
       locales/en/LC_MESSAGES/proton_rclone_gui.po
```

### Ready-to-run binary

A Linux x86_64 executable may be provided in the [GitHub releases](https://github.com/gorphex/proton-rclone-gui/releases) **for convenience**: it avoids installing Python and PySide6, but **rclone must still be installed** and configured.

> ⚠️ The binary is provided as a convenience, without warranty: the source remains the reference. Check the version stated in the release and test with non-critical data.

When there is demand, a **dedicated commit and tag are created for each released version**.

## Usage

1. Pick the rclone **remote** ("Refresh" reloads the list).
2. Set the **cloud root**: the cloud folder that holds your backups. It must already exist.
3. Choose the local **source folder** and the **target sub-folder**.
4. Start with **COPY**. With **SYNC**, run the simulation first and read the log.
5. Start the transfer.

## Warnings

- **SYNC mode can delete files in the cloud.** Always simulate first and keep a reasonable deletion limit.
- rclone's Proton Drive backend is in **beta** and relies on an API that is not publicly documented: a change on Proton's side may break it.
- The application **handles no passwords**: authentication is done in rclone's configuration.
- Provided **without any warranty** (see the license). Test on non-critical data first.

## Contributing

Bug reports and suggestions are welcome through GitHub issues. Please include your distribution, the rclone version (`rclone version`) and the PySide6 version.

## License

GNU GPL version 3 or later. See [LICENSE](LICENSE).

## Support

<!-- Optional: add a GitHub Sponsors, Ko-fi, etc. link here. -->

This project was developed with the help of AI tools, then reviewed and tested by its author.
