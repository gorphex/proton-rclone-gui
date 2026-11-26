# Rclone Sync GUI : interface graphique non officielle pour rclone,
# pensée pour Proton Drive.
#
# Copyright (C) 2026 Dominique
#
# Ce programme est un logiciel libre : vous pouvez le redistribuer et/ou le
# modifier selon les termes de la licence publique générale GNU publiée par
# la Free Software Foundation, soit la version 3 de la licence, soit (à votre
# gré) toute version ultérieure.
#
# Ce programme est distribué dans l'espoir qu'il sera utile, mais SANS AUCUNE
# GARANTIE, sans même la garantie implicite de COMMERCIALISATION ou
# d'ADÉQUATION À UN BUT PARTICULIER. Consultez le fichier LICENSE.
#
# SPDX-License-Identifier: GPL-3.0-or-later

import gettext
import locale
import os
import re
import shutil
import subprocess
import sys
import tempfile

from PySide6.QtCore import (
    QObject,
    QProcess,
    QThread,
    Signal,
    Slot,
    Qt,
    QTimer,
    QSettings,
)

from PySide6.QtGui import QTextCursor

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


APP_NAME = "Rclone Sync GUI"
APP_VERSION = "0.1.0"

# Les textes source sont en français. L'anglais est fourni par un catalogue
# gettext compilé dans locales/en/LC_MESSAGES/proton_rclone_gui.mo.
TRANSLATIONS_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "locales",
)

_TRANSLATION = gettext.NullTranslations()


def tr(message):
    """Traduit un texte source (français) selon la langue active."""

    return _TRANSLATION.gettext(message)


def set_language(language):
    """Active la langue demandée. « fr » laisse les textes sources."""

    global _TRANSLATION

    if language == "en":
        try:
            _TRANSLATION = gettext.translation(
                "proton_rclone_gui",
                localedir=TRANSLATIONS_DIR,
                languages=["en"],
            )
        except OSError:
            _TRANSLATION = gettext.NullTranslations()
    else:
        _TRANSLATION = gettext.NullTranslations()


def default_language():
    """Langue initiale : français si le système est francophone, sinon anglais."""

    try:
        name = locale.getlocale()[0] or ""
    except Exception:
        name = ""
    return "fr" if name.lower().startswith("fr") else "en"

# ============================================================
# WORKER RCLONE
# ============================================================

class RcloneWorker(QObject):

    output = Signal(str)
    finished = Signal(int)
    error = Signal(str)

    def __init__(self, command):
        super().__init__()

        self.command = command
        self.process = None
        self.cancel_requested = False

    @Slot()
    def run(self):

        try:

            # Préfixe visible, mais différent d'une ligne de commande :
            # worker_output ne doit PAS compter « --max-delete » présent
            # dans l'écho comme un plafond réellement atteint.
            self.output.emit(tr("(Commande) ") + " ".join(self.command))
            self.output.emit("")
            self.output.emit("=" * 70)

            self.process = subprocess.Popen(
                self.command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True,
            )

            for line in self.process.stdout:

                if self.cancel_requested:
                    break

                line = line.rstrip()

                if line:
                    self.output.emit(line)

            if self.cancel_requested:

                self._terminate_process()

                self.finished.emit(-2)
                return

            return_code = self.process.wait()

            self.finished.emit(return_code)

        except FileNotFoundError:

            self.error.emit(
                tr(
                    "Rclone est introuvable. "
                    "Vérifiez qu'il est installé et présent dans le PATH."
                )
            )

            self.finished.emit(-1)

        except Exception as e:

            self.error.emit(
                tr("Erreur lors de l'exécution de Rclone : {error}").format(
                    error=e
                )
            )

            self.finished.emit(-1)

    def cancel(self):

        # Le drapeau seul ne suffit pas : la boucle de lecture est bloquée
        # tant que rclone n'écrit rien. On envoie donc aussi l'arrêt au
        # processus ; sa sortie se ferme et la boucle se termine d'elle-même.
        self.cancel_requested = True

        process = self.process

        if process is not None and process.poll() is None:

            try:
                process.terminate()
            except Exception:
                pass

    def _terminate_process(self):

        if not self.process:
            return

        if self.process.poll() is not None:
            return

        try:

            self.process.terminate()

            try:

                self.process.wait(timeout=5)

            except subprocess.TimeoutExpired:

                self.process.kill()

        except Exception:
            pass


# ============================================================
# APPLICATION PRINCIPALE
# ============================================================

class ProtonDriveApp(QMainWindow):

    def __init__(self):

        super().__init__()

        self.setWindowTitle(
            f"{APP_NAME} {APP_VERSION} {tr('(non officiel)')}"
        )

        self.resize(900, 750)

        self.worker = None
        self.thread = None
        self.mount_process = None
        self._restarting = False

        # Journal du montage (rclone y écrit au lieu d'un tube non lu).
        # XDG_RUNTIME_DIR est privé à l'utilisateur : évite un nom
        # prévisible dans /tmp sur une machine partagée.
        runtime_dir = (
            os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
        )
        self.mount_log_path = os.path.join(
            runtime_dir,
            f"rclone-proton-mount-{os.getuid()}.log"
        )

        # Numéro de la dernière lecture des sous-dossiers : permet
        # d'ignorer une réponse devenue obsolète
        self.folders_request = 0

        # Dernier lancement : simulation ou transfert réel
        self.last_run_dry = False

        # Plafond de suppressions du dernier lancement
        self.last_run_max_delete = None
        self.max_delete_hit = False

        # Dossier racine des sauvegardes sur le Cloud : vide au
        # démarrage, puis restauré depuis QSettings s'il a été saisi
        # lors d'un lancement précédent.
        self.cloud_root = ""

        # Réglages persistants (QSettings) : restaurés par load_settings
        self.settings = QSettings(APP_NAME, APP_NAME)

        self.setup_ui()

        self.load_settings()

        if self.verifier_rclone():

            # Cette fonction charge aussi automatiquement
            # les sous-dossiers de la racine Cloud.
            self.refresh_remotes()

    # =======================================================
    # REGLAGES MEMORISES
    # =======================================================

    def load_settings(self):
        """Restaure remote, racine Cloud et dossiers du lancement précédent."""

        self.cloud_root = self.settings.value(
            "cloud_root", "", type=str
        ).strip()

        self.cloud_root_edit.setText(self.cloud_root)

        self.source_path.setText(
            self.settings.value("source_path", "", type=str)
        )

        self.mount_path.setText(
            self.settings.value("mount_point", "", type=str)
        )

        last_destination = self.settings.value(
            "destination", "", type=str
        )

        if last_destination:

            self.destination_combo.setEditText(last_destination)

        language = self.settings.value(
            "language", default_language(), type=str
        )

        self.language_combo.blockSignals(True)

        index = self.language_combo.findData(language)

        if index >= 0:

            self.language_combo.setCurrentIndex(index)

        self.language_combo.blockSignals(False)

    def save_settings(self):
        """Mémorise remote, racine Cloud et dossiers pour le prochain lancement."""

        self.settings.setValue(
            "remote",
            self.remote_combo.currentText().strip(),
        )

        self.settings.setValue("cloud_root", self.cloud_root)

        self.settings.setValue(
            "source_path",
            self.source_path.text().strip(),
        )

        self.settings.setValue(
            "mount_point",
            self.mount_path.text().strip(),
        )

        self.settings.setValue(
            "destination",
            self.destination_combo.currentText().strip(),
        )

        self.settings.setValue(
            "language",
            self.language_combo.currentData(),
        )

    def language_changed(self, _index=None):

        language = self.language_combo.currentData()

        self.settings.setValue("language", language)

        answer = QMessageBox.question(
            self,
            tr("Langue"),
            tr("Redémarrer l'application pour appliquer la langue ?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )

        if answer == QMessageBox.Yes:

            self.save_settings()

            self._restarting = True

            QProcess.startDetached(
                sys.executable,
                [os.path.abspath(__file__)],
            )

            self.close()

    # ========================================================
    # INTERFACE
    # ========================================================

    def setup_ui(self):

        central = QWidget()

        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)

        main_layout.setSpacing(12)

        # Langue de l'interface

        language_layout = QHBoxLayout()

        language_layout.addWidget(
            QLabel(tr("Langue :"))
        )

        self.language_combo = QComboBox()

        self.language_combo.addItem("Français", "fr")

        self.language_combo.addItem("English", "en")

        self.language_combo.currentIndexChanged.connect(
            self.language_changed
        )

        language_layout.addWidget(
            self.language_combo,
            1
        )

        language_layout.addStretch()

        main_layout.addLayout(
            language_layout
        )

        # ----------------------------------------------------
        # MONTAGE
        # ----------------------------------------------------

        mount_group = QGroupBox(
            tr("1. Montage Proton Drive (optionnel)")
        )

        mount_layout = QVBoxLayout(mount_group)

        # Remote

        remote_layout = QHBoxLayout()

        remote_layout.addWidget(
            QLabel(tr("Remote Rclone :"))
        )

        self.remote_combo = QComboBox()

        self.remote_combo.setEditable(False)

        remote_layout.addWidget(
            self.remote_combo,
            1
        )

        self.refresh_button = QPushButton(
            tr("🔄 Actualiser")
        )

        self.refresh_button.clicked.connect(
            self.refresh_remotes
        )

        remote_layout.addWidget(
            self.refresh_button
        )

        mount_layout.addLayout(
            remote_layout
        )

        # Point de montage

        mount_path_layout = QHBoxLayout()

        mount_path_layout.addWidget(
            QLabel(tr("Point de montage :"))
        )

        self.mount_path = QLineEdit()

        self.mount_path.setPlaceholderText(
            tr("ex. ~/ProtonDrive")
        )

        mount_path_layout.addWidget(
            self.mount_path,
            1
        )

        browse_mount = QPushButton(
            tr("Parcourir...")
        )

        browse_mount.clicked.connect(
            self.browse_mount_path
        )

        mount_path_layout.addWidget(
            browse_mount
        )

        mount_layout.addLayout(
            mount_path_layout
        )

        # Statut

        self.mount_status = QLabel(
            tr("Statut : Déconnecté")
        )

        self.mount_status.setAlignment(
            Qt.AlignCenter
        )

        mount_layout.addWidget(
            self.mount_status
        )

        # Boutons montage

        mount_buttons = QHBoxLayout()

        self.mount_button = QPushButton(
            tr("📂 Monter le Drive")
        )

        self.mount_button.clicked.connect(
            self.mount_drive
        )

        mount_buttons.addWidget(
            self.mount_button
        )

        self.unmount_button = QPushButton(
            tr("⏏ Démonter")
        )

        self.unmount_button.clicked.connect(
            self.unmount_drive
        )

        self.unmount_button.setEnabled(False)

        mount_buttons.addWidget(
            self.unmount_button
        )

        self.config_button = QPushButton(
            tr("⚙ Configurer Rclone")
        )

        self.config_button.clicked.connect(
            self.open_rclone_config
        )

        mount_buttons.addWidget(
            self.config_button
        )

        mount_layout.addLayout(
            mount_buttons
        )

        main_layout.addWidget(
            mount_group
        )

        # ----------------------------------------------------
        # TRANSFERT
        # ----------------------------------------------------

        transfer_group = QGroupBox(
            tr("2. Transfert direct vers Proton Drive")
        )

        transfer_layout = QVBoxLayout(
            transfer_group
        )

        # Source

        source_layout = QHBoxLayout()

        source_layout.addWidget(
            QLabel(tr("Dossier source :"))
        )

        self.source_path = QLineEdit()

        source_layout.addWidget(
            self.source_path,
            1
        )

        browse_source = QPushButton(
            tr("Parcourir...")
        )

        browse_source.clicked.connect(
            self.browse_source
        )

        source_layout.addWidget(
            browse_source
        )

        transfer_layout.addLayout(
            source_layout
        )

        # Racine Cloud

        root_layout = QHBoxLayout()

        root_layout.addWidget(
            QLabel(tr("Racine Cloud :"))
        )

        self.cloud_root_edit = QLineEdit()

        self.cloud_root_edit.setPlaceholderText(
            tr("ex. Backup")
        )

        self.cloud_root_edit.setToolTip(
            tr(
                "Dossier du Cloud qui contient vos sauvegardes. "
                "Il doit exister ; ses sous-dossiers sont proposés ci-dessous."
            )
        )

        self.cloud_root_edit.editingFinished.connect(
            self.cloud_root_edited
        )

        root_layout.addWidget(
            self.cloud_root_edit,
            1
        )

        transfer_layout.addLayout(
            root_layout
        )

        # Sous-dossier cible

        destination_layout = QHBoxLayout()

        destination_layout.addWidget(
            QLabel(tr("Sous-dossier cible :"))
        )

        self.destination_combo = QComboBox()

        self.destination_combo.setEditable(True)

        self.destination_combo.lineEdit().setPlaceholderText(
            tr("Choisir ou saisir un sous-dossier...")
        )

        destination_layout.addWidget(
            self.destination_combo,
            1
        )

        self.refresh_destination_button = QPushButton(
            "🔄"
        )

        self.refresh_destination_button.setToolTip(
            tr("Actualiser la liste des sous-dossiers")
        )

        self.refresh_destination_button.clicked.connect(
            self.refresh_cloud_folders
        )

        destination_layout.addWidget(
            self.refresh_destination_button
        )

        transfer_layout.addLayout(
            destination_layout
        )

        # Mode

        mode_layout = QHBoxLayout()

        self.copy_radio = QRadioButton(
            tr("COPY — recommandé")
        )

        self.copy_radio.setChecked(True)

        self.sync_radio = QRadioButton(
            tr("SYNC — miroir exact")
        )

        mode_layout.addWidget(
            QLabel(tr("Mode :"))
        )

        mode_layout.addWidget(
            self.copy_radio
        )

        mode_layout.addWidget(
            self.sync_radio
        )

        mode_layout.addStretch()

        transfer_layout.addLayout(
            mode_layout
        )

        info = QLabel(
            tr(
                "COPY n'efface pas les fichiers présents uniquement "
                "dans le Cloud. SYNC peut les supprimer."
            )
        )

        info.setWordWrap(True)

        transfer_layout.addWidget(
            info
        )

        # Simulation : rclone indique ce qu'il ferait sans rien modifier
        self.dry_run_check = QCheckBox(
            tr(
                "Simulation (--dry-run) : n'écrit ni ne supprime aucun fichier"
            )
        )

        transfer_layout.addWidget(
            self.dry_run_check
        )

        # Plafond de suppressions (utilisé seulement pour un SYNC réel)
        max_delete_layout = QHBoxLayout()

        max_delete_layout.addWidget(
            QLabel(tr("Suppressions maximum (SYNC réel) :"))
        )

        self.max_delete_spin = QSpinBox()

        self.max_delete_spin.setRange(1, 100000)

        self.max_delete_spin.setValue(20)

        self.max_delete_spin.setEnabled(False)

        self.max_delete_spin.setToolTip(
            tr(
                "Si le SYNC doit supprimer plus de fichiers que ce nombre, "
                "rclone s'arrête avec une erreur."
            )
        )

        max_delete_layout.addWidget(
            self.max_delete_spin
        )

        max_delete_layout.addStretch()

        transfer_layout.addLayout(
            max_delete_layout
        )

        # Choisir SYNC coche la simulation (on peut la décocher ensuite)
        self.sync_radio.toggled.connect(
            self.mode_changed
        )

        # Boutons transfert

        transfer_buttons = QHBoxLayout()

        self.start_button = QPushButton(
            tr("🚀 Lancer le transfert")
        )

        self.start_button.clicked.connect(
            self.start_transfer
        )

        transfer_buttons.addWidget(
            self.start_button
        )

        self.cancel_button = QPushButton(
            tr("⛔ Annuler")
        )

        self.cancel_button.clicked.connect(
            self.cancel_transfer
        )

        self.cancel_button.setEnabled(False)

        transfer_buttons.addWidget(
            self.cancel_button
        )

        transfer_layout.addLayout(
            transfer_buttons
        )

        main_layout.addWidget(
            transfer_group
        )

        # ----------------------------------------------------
        # PROGRESSION
        # ----------------------------------------------------

        self.progress_bar = QProgressBar()

        self.progress_bar.setRange(
            0,
            0
        )

        self.progress_bar.setTextVisible(True)

        self.progress_bar.setFormat("%p%")

        self.progress_bar.setVisible(False)

        main_layout.addWidget(
            self.progress_bar
        )

        # ----------------------------------------------------
        # JOURNAL
        # ----------------------------------------------------

        log_group = QGroupBox(
            tr("Journal Rclone")
        )

        log_layout = QVBoxLayout(log_group)

        self.log = QPlainTextEdit()

        self.log.setReadOnly(True)

        self.log.setMaximumBlockCount(5000)

        self.log.setLineWrapMode(
            QPlainTextEdit.NoWrap
        )

        log_layout.addWidget(
            self.log
        )

        clear_log_button = QPushButton(
            tr("Effacer le journal")
        )

        clear_log_button.clicked.connect(
            self.log.clear
        )

        log_layout.addWidget(
            clear_log_button
        )

        main_layout.addWidget(
            log_group,
            1
        )

        # Changement de remote

        self.remote_combo.currentTextChanged.connect(
            self.remote_changed
        )

    # ========================================================
    # LOG
    # ========================================================

    def write_log(self, text):

        self.log.appendPlainText(text)

        cursor = self.log.textCursor()

        cursor.movePosition(
            QTextCursor.End
        )

        self.log.setTextCursor(cursor)

    # ========================================================
    # COMMANDE RCLONE ASYNCHRONE (ne bloque pas l'interface)
    # ========================================================

    def run_async(self, command, on_done, timeout_s=30):
        """Lance une commande sans geler la fenêtre.

        on_done(code, stdout, stderr, timed_out) est appelée à la fin.
        """

        process = QProcess(self)

        # Aucune saisie possible : évite qu'une configuration rclone
        # protégée par mot de passe attende indéfiniment.
        process.setStandardInputFile(QProcess.nullDevice())

        timer = QTimer(process)
        timer.setSingleShot(True)

        state = {"timed_out": False, "done": False}

        def finish(code, status):

            if state["done"]:
                return

            state["done"] = True

            timer.stop()

            out = bytes(
                process.readAllStandardOutput()
            ).decode("utf-8", "replace")

            err = bytes(
                process.readAllStandardError()
            ).decode("utf-8", "replace")

            if (
                state["timed_out"]
                or status != QProcess.ExitStatus.NormalExit
            ):
                code = -1

            process.deleteLater()

            on_done(code, out, err, state["timed_out"])

        def failed(error):

            if error != QProcess.ProcessError.FailedToStart:
                return

            if state["done"]:
                return

            state["done"] = True

            timer.stop()

            process.deleteLater()

            on_done(
                -1,
                "",
                tr("Rclone est introuvable ou ne peut pas démarrer."),
                False
            )

        def timeout():

            state["timed_out"] = True

            process.kill()

        process.finished.connect(finish)
        process.errorOccurred.connect(failed)
        timer.timeout.connect(timeout)

        process.start(command[0], command[1:])

        timer.start(timeout_s * 1000)

    # ========================================================
    # VERIFICATION RCLONE
    # ========================================================

    def verifier_rclone(self):

        if shutil.which("rclone") is None:

            QMessageBox.critical(
                self,
                tr("Rclone introuvable"),
                tr(
                    "Rclone n'est pas installé ou n'est pas présent "
                    "dans le PATH."
                )
            )

            self.mount_button.setEnabled(False)

            self.start_button.setEnabled(False)

            return False

        try:

            result = subprocess.run(
                ["rclone", "version"],
                capture_output=True,
                text=True,
                timeout=5
            )

            if result.returncode == 0:

                first_line = (
                    result.stdout.splitlines()[0]
                    if result.stdout
                    else tr("Version inconnue")
                )

                self.write_log(
                    f"✓ {first_line}"
                )

                return True

        except Exception as e:

            self.write_log(
                tr("Erreur Rclone : {error}").format(error=e)
            )

        return False

    # ========================================================
    # REMOTES
    # ========================================================

    def refresh_remotes(self):

        self.refresh_button.setEnabled(False)

        self.run_async(
            ["rclone", "listremotes"],
            self.remotes_loaded,
            10
        )

    def remotes_loaded(self, code, out, err, timed_out):

        self.refresh_button.setEnabled(True)

        if timed_out:

            QMessageBox.critical(
                self,
                tr("Erreur Rclone"),
                tr("Délai dépassé lors de la lecture des remotes.")
            )

            return

        if code != 0:

            QMessageBox.critical(
                self,
                tr("Erreur Rclone"),
                err.strip()
                or tr("Impossible de récupérer les remotes.")
            )

            return

        remotes = [
            line.strip().rstrip(":")
            for line in out.splitlines()
            if line.strip()
        ]

        current = self.remote_combo.currentText()

        saved = self.settings.value("remote", "", type=str)

        self.remote_combo.blockSignals(True)

        self.remote_combo.clear()

        self.remote_combo.addItems(remotes)

        if current in remotes:

            self.remote_combo.setCurrentText(
                current
            )

        elif saved in remotes:

            # Remote du lancement précédent (première instantané de la
            # liste, ou « Actualiser » avant tout choix)
            self.remote_combo.setCurrentText(saved)

        elif "protondrive" in remotes:

            self.remote_combo.setCurrentText(
                "protondrive"
            )

        elif remotes:

            self.remote_combo.setCurrentIndex(0)

        self.remote_combo.blockSignals(False)

        self.write_log(
            tr("✓ {count} remote(s) détecté(s).").format(
                count=len(remotes)
            )
        )

        # Une seule recherche des sous-dossiers
        self.refresh_cloud_folders()

    # ========================================================
    # CHANGEMENT DE REMOTE
    # ========================================================

    def remote_changed(self):

        self.refresh_cloud_folders()

    # ========================================================
    # LISTE DES SOUS-DOSSIERS
    # ========================================================

    def refresh_cloud_folders(self):

        remote = self.remote_combo.currentText().strip()

        if not remote:
            return

        if not self.cloud_root:

            self.write_log(
                tr(
                    "Saisissez la racine Cloud pour lister ses sous-dossiers."
                )
            )

            return

        current_folder = (
            self.destination_combo.currentText().strip()
        )

        self.write_log(
            tr("Lecture des sous-dossiers de {target}").format(
                target=f"{remote}:{self.cloud_root}"
            )
        )

        self.folders_request += 1

        request = self.folders_request

        # "lsf --dirs-only" renvoie un nom de dossier par ligne, avec une
        # barre finale. Contrairement à "lsd", les noms contenant des
        # espaces restent entiers.
        self.run_async(
            [
                "rclone",
                "lsf",
                "--dirs-only",
                f"{remote}:{self.cloud_root}"
            ],
            lambda code, out, err, timed_out: self.folders_loaded(
                request,
                current_folder,
                code,
                out,
                err,
                timed_out
            ),
            30
        )

    def folders_loaded(
        self,
        request,
        current_folder,
        code,
        out,
        err,
        timed_out
    ):

        # Une lecture plus récente a été lancée entre-temps
        if request != self.folders_request:
            return

        if timed_out:

            self.write_log(
                tr(
                    "✗ Délai dépassé lors de la récupération "
                    "des dossiers Cloud."
                )
            )

            return

        if code != 0:

            error = (
                err.strip()
                or tr("Impossible de récupérer les sous-dossiers.")
            )

            self.write_log(
                tr("✗ Erreur lecture dossiers : {error}").format(
                    error=error
                )
            )

            return

        folders = []

        for line in out.splitlines():

            name = line.rstrip("\r\n").rstrip("/")

            if name:
                folders.append(name)

        folders.sort(
            key=str.lower
        )

        self.destination_combo.blockSignals(True)

        self.destination_combo.clear()

        self.destination_combo.addItems(
            folders
        )

        if current_folder:

            index = self.destination_combo.findText(
                current_folder
            )

            if index >= 0:

                self.destination_combo.setCurrentIndex(index)

            else:

                self.destination_combo.setEditText(
                    current_folder
                )

        else:

            # Aucun dossier présélectionné : l'utilisateur doit choisir
            self.destination_combo.setCurrentIndex(-1)

            self.destination_combo.setEditText("")

        self.destination_combo.blockSignals(False)

        self.write_log(
            tr("✓ {count} sous-dossier(s) trouvé(s) dans {root}.").format(
                count=len(folders),
                root=self.cloud_root,
            )
        )

    # ========================================================
    # PARCOURIR
    # ========================================================

    def browse_mount_path(self):

        path = QFileDialog.getExistingDirectory(
            self,
            tr("Choisir le point de montage")
        )

        if path:

            self.mount_path.setText(path)

    def browse_source(self):

        path = QFileDialog.getExistingDirectory(
            self,
            tr("Choisir le dossier source")
        )

        if path:

            self.source_path.setText(path)

    # ========================================================
    # CONFIGURATION RCLONE
    # ========================================================

    def open_rclone_config(self):

        terminals = [
            ["konsole", "-e", "rclone", "config"],
            ["gnome-terminal", "--", "rclone", "config"],
            ["xfce4-terminal", "-e", "rclone", "config"],
            ["x-terminal-emulator", "-e", "rclone", "config"],
        ]

        for command in terminals:

            if shutil.which(command[0]):

                try:

                    subprocess.Popen(command)

                    self.write_log(
                        tr("✓ rclone config lancé.")
                    )

                    return

                except Exception:
                    continue

        QMessageBox.information(
            self,
            tr("Configuration Rclone"),
            tr(
                "Aucun terminal compatible n'a été détecté.\n\n"
                "Lancez manuellement :\n\n"
                "rclone config"
            )
        )

    # ========================================================
    # MONTAGE
    # ========================================================

    def mount_drive(self):

        remote = self.remote_combo.currentText().strip()

        raw_mount_point = self.mount_path.text().strip()

        if not remote:

            QMessageBox.warning(
                self,
                tr("Remote manquant"),
                tr("Sélectionnez un remote Rclone.")
            )

            return

        # abspath("") renvoie le dossier courant : on teste le texte
        # saisi AVANT de le transformer en chemin.
        if not raw_mount_point:

            QMessageBox.warning(
                self,
                tr("Point de montage"),
                tr("Indiquez un point de montage.")
            )

            return

        mount_point = os.path.abspath(
            os.path.expanduser(raw_mount_point)
        )

        try:

            os.makedirs(
                mount_point,
                exist_ok=True
            )

        except OSError as e:

            QMessageBox.critical(
                self,
                tr("Erreur"),
                str(e)
            )

            return

        if os.path.ismount(mount_point):

            self.mount_status.setText(
                tr("Statut : {remote} connecté ✔").format(
                    remote=remote
                )
            )

            self.mount_button.setEnabled(False)

            self.unmount_button.setEnabled(True)

            return

        command = [
            "rclone",
            "mount",
            f"{remote}:",
            mount_point,
            "--vfs-cache-mode",
            "full",
            "--transfers",
            "2",
            "--checkers",
            "2",
            "--fast-list",
            "--log-file",
            self.mount_log_path,
        ]

        self.write_log(tr("Lancement du montage :"))
        self.write_log(" ".join(command))

        try:

            self.mount_process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            self.mount_status.setText(
                tr("Statut : {remote} connexion...").format(
                    remote=remote
                )
            )

            self.mount_button.setEnabled(False)

            self.check_mount(
                remote,
                mount_point,
                0
            )

        except Exception as e:

            QMessageBox.critical(
                self,
                tr("Erreur de montage"),
                str(e)
            )

            self.mount_button.setEnabled(True)

    def mount_log_tail(self, lines=15):
        """Dernières lignes du journal de montage rclone."""

        try:

            with open(
                self.mount_log_path,
                encoding="utf-8",
                errors="replace"
            ) as f:

                return "".join(f.readlines()[-lines:])

        except OSError:

            return ""

    def check_mount(
        self,
        remote,
        mount_point,
        attempt
    ):

        if os.path.ismount(mount_point):

            self.mount_status.setText(
                tr("Statut : {remote} connecté ✔").format(
                    remote=remote
                )
            )

            self.unmount_button.setEnabled(True)

            self.write_log(
                tr("✓ Drive monté sur {mount_point}").format(
                    mount_point=mount_point
                )
            )

            return

        if (
            self.mount_process
            and self.mount_process.poll() is not None
        ):

            error = self.mount_log_tail()

            self.write_log(
                tr("✗ Le processus de montage s'est arrêté.")
            )

            if error:

                self.write_log(
                    error.strip()
                )

            self.mount_process = None

            self.mount_button.setEnabled(True)
            self.unmount_button.setEnabled(False)

            self.mount_status.setText(
                tr("Statut : erreur ❌")
            )

            return

        if attempt >= 15:

            # Le montage n'a pas abouti dans le délai : ne pas laisser
            # rclone mount tourner en arrière-plan et afficher un statut
            # erroné s'il se termine tardivement.
            process = self.mount_process

            if process is not None and process.poll() is None:

                try:

                    process.terminate()

                    try:

                        process.wait(timeout=5)

                    except subprocess.TimeoutExpired:

                        process.kill()

                except Exception:

                    pass

            self.mount_process = None

            self.write_log(
                tr("✗ Délai de montage dépassé.")
            )

            self.mount_status.setText(
                tr("Statut : délai dépassé ❌")
            )

            self.mount_button.setEnabled(True)
            self.unmount_button.setEnabled(False)

            return

        self.mount_status.setText(
            tr("Statut : connexion... {step}/15").format(
                step=attempt + 1
            )
        )

        QTimer.singleShot(
            1000,
            lambda: self.check_mount(
                remote,
                mount_point,
                attempt + 1
            )
        )

    # ========================================================
    # DEMONTAGE
    # ========================================================

    def unmount_drive(self):

        raw_mount_point = self.mount_path.text().strip()

        if not raw_mount_point:

            QMessageBox.warning(
                self,
                tr("Point de montage"),
                tr("Indiquez le point de montage à démonter.")
            )

            return

        mount_point = os.path.abspath(
            os.path.expanduser(raw_mount_point)
        )

        commands = []

        if shutil.which("fusermount3"):

            commands.append(
                ["fusermount3", "-u", mount_point]
            )

        if shutil.which("fusermount"):

            commands.append(
                ["fusermount", "-u", mount_point]
            )

        if shutil.which("umount"):

            commands.append(
                ["umount", mount_point]
            )

        for command in commands:

            try:

                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=10
                )

                if result.returncode == 0:

                    self.write_log(
                        tr("✓ Drive démonté.")
                    )

                    self.mount_status.setText(
                        tr("Statut : Déconnecté")
                    )

                    self.mount_button.setEnabled(True)

                    self.unmount_button.setEnabled(False)

                    self.mount_process = None

                    return

            except Exception:
                continue

        QMessageBox.warning(
            self,
            tr("Démontage"),
            tr("Impossible de démonter le Drive.")
        )

    # ========================================================
    # RACINE CLOUD
    # ========================================================

    def read_cloud_root(self):
        """Lit la racine saisie et la valide.

        Retourne (racine, message d'erreur). Une racine vide ou "." ferait
        pointer un SYNC vers la racine du Cloud entier.
        """

        root = self.cloud_root_edit.text().strip().rstrip("/")

        error = self.verifier_destination(
            root,
            tr("dossier racine"),
            tr("Dossier racine"),
        )

        if error:

            return self.cloud_root, error

        return root, ""

    def cloud_root_edited(self):

        # Champ vidé : plus de racine, la liste des sous-dossiers est vidée
        if not self.cloud_root_edit.text().strip():

            if self.cloud_root:

                self.cloud_root = ""

                self.folders_request += 1

                self.destination_combo.clear()

                self.write_log(tr("Racine Cloud effacée"))

            return

        root, error = self.read_cloud_root()

        if error:

            self.notify(
                QMessageBox.Icon.Warning,
                tr("Racine Cloud"),
                error
            )

            self.cloud_root_edit.setText(self.cloud_root)

            return

        if root == self.cloud_root:
            return

        self.cloud_root = root

        self.write_log(
            tr("Racine Cloud : {root}").format(root=root)
        )

        self.refresh_cloud_folders()

    # ========================================================
    # SECURITE DU TRANSFERT
    # ========================================================

    def mode_changed(self, sync_checked):

        # Le plafond de suppressions ne concerne que SYNC
        self.max_delete_spin.setEnabled(sync_checked)

        if sync_checked:

            self.dry_run_check.setChecked(True)

    @staticmethod
    def verifier_destination(destination, label=None, short_label=None):
        """Retourne un message d'erreur, ou "" si la destination convient.

        Refuse les valeurs qui feraient pointer le transfert vers la racine
        de la sauvegarde ou en dehors (".", "..", chemin absolu...) :
        avec SYNC, la racine serait alignée sur la source et les autres
        sous-dossiers supprimés.
        """

        label = label or tr("sous-dossier cible")

        short_label = short_label or tr("Sous-dossier")

        if not destination:

            return tr("Sélectionnez ou indiquez un {label}.").format(
                label=label
            )

        if destination.startswith("/"):

            return tr(
                "Le {label} ne doit pas commencer par « / ».\n"
                "Indiquez un nom relatif à la racine de sauvegarde."
            ).format(label=label)

        for part in destination.split("/"):

            if part.strip() in ("", ".", ".."):

                return tr(
                    "{label} invalide : « . », « .. » et les "
                    "segments vides sont refusés."
                ).format(label=short_label)

        return ""

    # ========================================================
    # TRANSFERT
    # ========================================================

    def start_transfer(self):

        remote = self.remote_combo.currentText().strip()

        raw_source = self.source_path.text().strip()

        destination = (
            self.destination_combo.currentText().strip().rstrip("/")
        )

        if not remote:

            QMessageBox.warning(
                self,
                "Remote",
                tr("Sélectionnez un remote Rclone.")
            )

            return

        # abspath("") renvoie le dossier courant : on teste le texte
        # saisi AVANT de le transformer en chemin.
        if not raw_source:

            QMessageBox.warning(
                self,
                tr("Source"),
                tr("Sélectionnez un dossier source.")
            )

            return

        source = os.path.abspath(
            os.path.expanduser(raw_source)
        )

        if not os.path.isdir(source):

            QMessageBox.critical(
                self,
                tr("Source inexistante"),
                tr("Le dossier n'existe pas :\n\n{source}").format(
                    source=source
                )
            )

            return

        destination_error = self.verifier_destination(destination)

        if destination_error:

            QMessageBox.warning(
                self,
                tr("Destination"),
                destination_error
            )

            return

        root, root_error = self.read_cloud_root()

        if root_error:

            QMessageBox.warning(
                self,
                tr("Racine Cloud"),
                root_error
            )

            return

        self.cloud_root = root

        dry_run = self.dry_run_check.isChecked()

        # Mode

        if self.sync_radio.isChecked():

            if dry_run:

                avertissement = tr(
                    "Simulation : aucun fichier ne sera modifié "
                    "ni supprimé."
                )

            else:

                avertissement = tr(
                    "ATTENTION : ce transfert est RÉEL.\n"
                    "Les fichiers présents uniquement dans le Cloud "
                    "seront supprimés."
                )

            answer = QMessageBox.warning(
                self,
                "⚠ SYNC",
                tr(
                    "Le mode SYNC va faire correspondre "
                    "la destination avec la source.\n\n"
                    "Source : {source}\n"
                    "Destination : {destination}\n\n"
                    "{warning}\n\n"
                    "Voulez-vous réellement continuer ?"
                ).format(
                    source=source,
                    destination=f"{remote}:{self.cloud_root}/{destination}",
                    warning=avertissement,
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )

            if answer != QMessageBox.Yes:
                return

            operation = "sync"

        else:

            operation = "copy"

        # Destination Cloud

        cloud_destination = (
            f"{remote}:{self.cloud_root}/{destination}"
        )

        # Commande Rclone

        command = [
            "rclone",
            operation,
            source,
            cloud_destination,
            "--transfers",
            "2",
            "--checkers",
            "2",
            "--fast-list",
            "--no-unicode-normalization",
            "--protondrive-replace-existing-draft=true",
            "--stats",
            "2s",
            "--stats-one-line",
            "--stats-log-level",
            "NOTICE",
        ]

        # Plafond de suppressions : SYNC réel uniquement
        self.last_run_max_delete = None

        self.max_delete_hit = False

        if operation == "sync" and not dry_run:

            self.last_run_max_delete = self.max_delete_spin.value()

            command.extend(
                ["--max-delete", str(self.last_run_max_delete)]
            )

        if dry_run:

            # -v : rclone liste chaque action qu'il ferait
            command.extend(["--dry-run", "-v"])

        self.last_run_dry = dry_run

        self.write_log("")
        self.write_log("=" * 70)

        self.write_log(
            tr("🚀 Rclone {operation}").format(
                operation=operation.upper()
            )
            + (
                tr(" — SIMULATION (aucune modification)")
                if dry_run
                else ""
            )
        )

        self.write_log(
            f"Source      : {source}"
        )

        self.write_log(
            f"Destination : {cloud_destination}"
        )

        self.write_log(
            tr("Gestion des drafts Proton : activée")
        )

        if self.last_run_max_delete is not None:

            self.write_log(
                tr("Suppressions maximum : {count}").format(
                    count=self.last_run_max_delete
                )
            )

        self.write_log("=" * 70)

        self.start_button.setEnabled(False)

        self.cancel_button.setEnabled(True)

        # Mouvement indéterminé jusqu'à la première ligne avec un pourcentage
        self.progress_bar.setRange(0, 0)

        self.progress_bar.setVisible(True)

        # Thread

        self.thread = QThread()

        self.worker = RcloneWorker(command)

        self.worker.moveToThread(
            self.thread
        )

        self.thread.started.connect(
            self.worker.run
        )

        self.worker.output.connect(
            self.worker_output
        )

        self.worker.error.connect(
            self.worker_error
        )

        self.worker.finished.connect(
            self.transfer_finished
        )

        self.worker.finished.connect(
            self.thread.quit
        )

        self.worker.finished.connect(
            self.worker.deleteLater
        )

        self.thread.finished.connect(
            self.thread.deleteLater
        )

        self.thread.start()

    # ========================================================
    # ANNULATION
    # ========================================================

    def cancel_transfer(self):

        if not self.worker:
            return

        answer = QMessageBox.question(
            self,
            "Annuler",
            tr("Voulez-vous interrompre le transfert ?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if answer == QMessageBox.Yes:

            self.worker.cancel()

            self.write_log(
                tr("⛔ Annulation demandée...")
            )

            self.cancel_button.setEnabled(False)

    # ========================================================
    # FIN TRANSFERT
    # ========================================================

    @Slot(int)
    def transfer_finished(self, return_code):

        self.progress_bar.setVisible(False)

        self.start_button.setEnabled(True)

        self.cancel_button.setEnabled(False)

        self.worker = None

        self.write_log("=" * 70)

        if return_code == 0 and getattr(self, "last_run_dry", False):

            self.write_log(
                tr("✓ SIMULATION TERMINÉE — aucun fichier modifié")
            )

            self.notify(
                QMessageBox.Icon.Information,
                tr("Simulation terminée"),
                tr(
                    "La simulation est terminée : aucun fichier n'a été "
                    "modifié.\n\nConsultez le journal, puis décochez "
                    "« Simulation » pour lancer le transfert réel."
                )
            )

        elif return_code == 0:

            self.write_log(
                tr("✓ TRANSFERT TERMINÉ AVEC SUCCÈS")
            )

            self.notify(
                QMessageBox.Icon.Information,
                tr("Terminé"),
                tr("Le transfert Rclone est terminé avec succès.")
            )

        elif return_code == -2:

            self.write_log(
                tr("⛔ TRANSFERT ANNULÉ")
            )

        elif self.max_delete_hit:

            self.write_log(
                tr(
                    "✗ SYNC arrêté : le plafond de suppressions "
                    "(--max-delete) a été atteint."
                )
            )

            self.notify(
                QMessageBox.Icon.Warning,
                tr("Plafond de suppressions atteint"),
                tr(
                    "Le SYNC voulait supprimer plus de fichiers que la "
                    "limite ({limit}) et s'est arrêté.\n\n"
                    "Vérifiez la source et la destination. Si c'est normal, "
                    "augmentez « Suppressions maximum » et relancez, de "
                    "préférence d'abord en simulation."
                ).format(limit=self.last_run_max_delete)
            )

        else:

            self.write_log(
                tr("✗ Rclone s'est terminé avec le code {code}").format(
                    code=return_code
                )
            )

            self.notify(
                QMessageBox.Icon.Critical,
                tr("Erreur Rclone"),
                tr(
                    "Rclone s'est terminé avec le code {code}.\n\n"
                    "Consultez le journal pour connaître le détail."
                ).format(code=return_code)
            )

        self.write_log("=" * 70)

    # ========================================================
    # ALERTE NON BLOQUANTE
    # ========================================================

    def notify(self, icon, title, text):
        """Affiche une alerte sans bloquer la fenêtre principale.

        Une alerte modale (QMessageBox.warning...) bloque toute la fenêtre
        tant qu'elle est ouverte, et si elle passe derrière, le programme
        semble figé. Ici la fenêtre reste utilisable, l'alerte est amenée
        au premier plan et se supprime d'elle-même à la fermeture.
        """

        box = QMessageBox(self)

        box.setIcon(icon)

        box.setWindowTitle(title)

        box.setText(text)

        box.setStandardButtons(QMessageBox.StandardButton.Ok)

        box.setWindowModality(Qt.WindowModality.NonModal)

        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        box.show()

        box.raise_()

        box.activateWindow()

    # ========================================================
    # SORTIE WORKER
    # ========================================================

    # Message exact de rclone quand le plafond de suppressions est atteint.
    # Ne pas chercher simplement « max-delete » : une erreur qui cite
    # l'option, ou « --max-delete-size », ne doit pas déclencher l'alerte.
    MAX_DELETE_RE = re.compile(
        r"(--max-delete threshold reached|max delete count reached)",
        re.IGNORECASE,
    )

    # Ligne de statistiques rclone (--stats-one-line), par exemple :
    #   "1.234 MiB / 3.4 MiB, 36%, 1.2 MiB/s, ETA 2s"
    STATS_RE = re.compile(
        r"([\d.,]+)\s*[A-Za-z]*B?\s*/\s*([\d.,]+)\s*[A-Za-z]*B,"
        r"\s*(\d{1,3})%\s*,\s*([^,]+),\s*ETA\s*(.*)$"
    )

    @staticmethod
    def parse_stats(text):
        """Retourne (pourcentage, vitesse, durée restante) ou None.

        None aussi quand le volume total est encore nul (rien à transférer
        ou analyse en cours) : le pourcentage n'a alors pas de sens.
        """

        found = ProtonDriveApp.STATS_RE.search(text)

        if not found:
            return None

        try:

            total = float(found.group(2).replace(",", "."))

        except ValueError:

            return None

        if total <= 0:
            return None

        percent = max(0, min(100, int(found.group(3))))

        return percent, found.group(4).strip(), found.group(5).strip()

    def update_progress(self, text):

        # En simulation rien n'est transféré : le pourcentage ne dit rien
        if self.last_run_dry:
            return

        stats = self.parse_stats(text)

        if stats is None:
            return

        percent, speed, eta = stats

        if self.progress_bar.maximum() == 0:

            self.progress_bar.setRange(0, 100)

        self.progress_bar.setFormat(
            f"%p% — {speed}, ETA {eta}"
        )

        self.progress_bar.setValue(percent)

    @Slot(str)
    def worker_output(self, text):

        # Ignorer l'écho de la commande : il contient "--max-delete" et
        # déclencherait à tort le plafond dès le premier lancement SYNC.
        if text.startswith(("(Commande) ", tr("(Commande) "))):

            self.write_log(text)

            return

        # rclone signale le plafond atteint avec des formulations
        # différentes selon la version : « --max-delete threshold
        # reached » (rclone actuel) ou « max delete count reached »
        # (versions plus anciennes). On cherche les deux.
        # Seuls les messages réels de rclone comptent. Une ligne d'aide ou
        # une erreur qui mentionne l'option ne doit pas déclencher l'alerte.
        if (
            self.last_run_max_delete is not None
            and self.MAX_DELETE_RE.search(text)
        ):

            self.max_delete_hit = True

        self.update_progress(text)

        self.write_log(text)

    # ========================================================
    # ERREUR WORKER
    # ========================================================

    @Slot(str)
    def worker_error(self, message):

        self.write_log(
            tr("ERREUR : {message}").format(message=message)
        )

    # ========================================================
    # FERMETURE APPLICATION
    # ========================================================

    def closeEvent(self, event):

        if self._restarting:

            self.save_settings()

            event.accept()

            return

        if self.worker:

            answer = QMessageBox.question(
                self,
                tr("Transfert en cours"),
                tr(
                    "Un transfert Rclone est actuellement en cours.\n\n"
                    "Voulez-vous vraiment quitter ?"
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )

            if answer != QMessageBox.Yes:

                event.ignore()
                return

            thread = self.thread

            self.worker.cancel()

            # Attendre la fin du thread avant de fermer : sinon Qt le
            # détruit en plein travail et rclone peut rester en arrière-plan.
            if thread is not None:

                thread.quit()

                thread.wait(10000)

        if (
            self.mount_process
            and self.mount_process.poll() is None
        ):

            answer = QMessageBox.question(
                self,
                tr("Drive monté"),
                tr(
                    "Le Drive est encore monté.\n\n"
                    "Voulez-vous le démonter avant de quitter ?"
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes
            )

            if answer == QMessageBox.Yes:

                self.unmount_drive()

        # Mémoriser remote et dossiers pour le prochain lancement
        self.save_settings()

        event.accept()


# ============================================================
# MAIN
# ============================================================

def main():

    settings = QSettings(APP_NAME, APP_NAME)

    set_language(settings.value("language", default_language(), type=str))

    app = QApplication([])

    app.setApplicationName(
        APP_NAME
    )

    window = ProtonDriveApp()

    window.show()

    app.exec()


if __name__ == "__main__":
    main()