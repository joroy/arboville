from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO

from .base import capture_existante, connexion, enregistrer_capture


TYPES_AUDIO = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
}


def horodatage_utc(valeur):
    date = datetime.fromisoformat(valeur)
    if date.utcoffset() is None:
        raise ValueError("Indique un horodatage ISO 8601 avec Z ou un décalage UTC.")
    return date.astimezone(UTC).isoformat(timespec="microseconds")


class Transcripteur:
    def __init__(self, modele, langue):
        self.modele = modele
        self.langue = langue
        self.whisper = None

    def __call__(self, audio):
        try:
            from faster_whisper import WhisperModel
        except ImportError as erreur:
            raise ValueError("Installe le moteur de transcription avec just deps-audio.") from erreur

        try:
            if self.whisper is None:
                self.whisper = WhisperModel(self.modele, device="cpu", compute_type="int8")
            segments, _ = self.whisper.transcribe(BytesIO(audio), language=self.langue, vad_filter=True)
            return " ".join(segment.text.strip() for segment in segments).strip()
        except Exception as erreur:
            raise ValueError(f"La transcription audio a échoué. {erreur}") from erreur


def transcrire_audio(audio, modele, langue):
    return Transcripteur(modele, langue)(audio)


def importer_capture(base, audio, source, date, *, transcription=None, modele="base", langue="fr"):
    def transcrire(contenu):
        if transcription is not None:
            return transcription.read_text(encoding="utf-8-sig").strip()
        return transcrire_audio(contenu, modele, langue)

    return importer_audio(base, audio, source, date, audio.read_bytes, transcrire)


def importer_audio(base, audio, source, date, lire, transcrire, *, webhook=None):
    source = source.strip()
    if not source:
        raise ValueError("Indique la source de la capture.")
    capture_utc = horodatage_utc(date)
    type_audio = TYPES_AUDIO.get(audio.suffix.lower())
    if type_audio is None:
        raise ValueError("Choisis un enregistrement WAV, MP3 ou M4A.")
    contenu = lire()
    if not contenu:
        raise ValueError("L’enregistrement est vide.")
    empreinte = sha256(contenu).hexdigest()
    with connexion(base) as db:
        identifiant = capture_existante(db, source, capture_utc, empreinte)
    if identifiant is not None:
        return identifiant, False

    texte = transcrire(contenu)
    with connexion(base) as db:
        return enregistrer_capture(
            db, source=source, capture_utc=capture_utc, sha256=empreinte,
            nom=audio.name, type_audio=type_audio, texte=texte, contenu=contenu, webhook=webhook,
        )