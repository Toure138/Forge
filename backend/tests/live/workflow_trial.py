"""The trial of the examples with a real model (spec 019, Q5; plan « Essai réel »): each example,
launched once on a few short texts, through the API, for the user to judge what it writes. No model
is chosen nor called here: `test_workflow_examples_live.py` brings the real one,
`tests/test_workflow_trial.py` a fake one, to rehearse it for free.

What keeps the trial under what the user agreed to:

- nothing starts when the maximums of the five examples, with the prices of the catalog, exceed it;
- the account of the person has, for limit, the sum of the maximums still to play: the server
  itself refuses any call beyond;
- the file of an example is created BEFORE its launch. An example that has a file is not played
  again, however it ended; nothing is ever tried again by itself;
- the cheapest example goes first, and the first one that does not end with a complete text stops
  the trial: a provider that is down is not paid for the others.

A result tells how a failure is named, never what the exception says: a provider may quote a key.
"""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from fastapi.testclient import TestClient

from app.agents.blocks.limits import Limits
from app.agents.workflow.cost import maximum_micros
from app.core.config import Settings
from app.core.llm import ModelEntry
from app.services.spending import MICROS_PER_DOLLAR
from tests.api.analyst import allow
from tests.api.test_conversations import sse_events
from tests.api.test_workflow_approval import approve
from tests.api.workflow import WORKFLOWS, Office
from tests.conftest import REPO_ROOT
from tests.factories import World
from tests.test_workflow_examples import EXAMPLES, TRIAL_CAP_MICROS, accepted, sent

RESULTS: Final = REPO_ROOT / "data" / "workflow-examples"  # ignored by git, as all of `data/`

# Texts written for the trial: no company, person nor document of theirs exists. The third contract
# says nothing of penalties, so that « non trouvé » can be seen.
DOCUMENTS: Final[Mapping[str, Mapping[str, Sequence[str]]]] = {
    "contracts": {
        "Contrat Nettoyage Lumibrel.pdf": (
            "Contrat de prestation de nettoyage des bureaux, conclu avec la société Lumibrel. "
            "Il prend effet le 1er février 2026 pour une durée de deux ans, renouvelable par "
            "périodes d'un an.",
            "Résiliation : chaque partie peut mettre fin au contrat avec un préavis de trois mois, "
            "par lettre recommandée.",
            "Pénalités : tout passage manqué donne lieu à une pénalité de 80 euros, dans la limite "
            "de 5 % du montant mensuel. Le montant mensuel est de 1 450 euros hors taxes.",
        ),
        "Contrat Maintenance Ostravine.pdf": (
            "Contrat de maintenance des ascenseurs, conclu avec la société Ostravine le 15 mars "
            "2025, pour une durée ferme de trois ans.",
            "Résiliation : le préavis est de six mois avant la fin de la période en cours. Sans "
            "préavis, le contrat est reconduit pour un an.",
            "Pénalités : en cas d'intervention au-delà de quatre heures, le prestataire doit 150 "
            "euros par heure de retard.",
        ),
        "Contrat Gardiennage Tervolis.pdf": (
            "Contrat de gardiennage du site principal, conclu avec la société Tervolis. Durée : "
            "un an à compter du 1er septembre 2026, sans reconduction automatique.",
            "Résiliation : préavis d'un mois, par écrit. Le prestataire remet les clés et les "
            "badges le dernier jour du contrat.",
            "Prix : 2 900 euros hors taxes par mois, révisés une fois par an.",
        ),
    },
    "news": {
        "Procédure notes de frais.pdf": (
            "Nouvelle procédure de notes de frais, applicable à tous les salariés à partir du 1er "
            "du mois prochain.",
            "Les justificatifs sont déposés en ligne dans les dix jours. Le plafond d'un repas "
            "passe de 19 à 22 euros. Au-delà de 200 euros, l'accord du responsable est exigé avant "
            "la dépense.",
        ),
        "Note horaires accueil.pdf": (
            "Note interne : l'accueil ouvre désormais de 8 h à 18 h, au lieu de 9 h à 17 h. Le "
            "changement concerne l'équipe d'accueil et les visiteurs, dès lundi.",
            "Le vendredi, l'accueil ferme à 16 h 30, comme avant.",
        ),
        "Consigne mots de passe.pdf": (
            "Consigne du service informatique : les mots de passe comptent au moins quatorze "
            "caractères. Ils ne changent plus tous les trois mois, seulement en cas de doute.",
            "Les prestataires extérieurs ont jusqu'à la fin du trimestre pour s'y conformer.",
        ),
    },
    "letter": {
        "Conditions générales de vente.pdf": (
            "Conditions de vente, article 4, livraison : le délai est de dix jours ouvrés après la "
            "commande. Au-delà de vingt jours, le client peut annuler et être remboursé.",
            "Article 7, retours : un produit non utilisé peut être rendu dans les trente jours. "
            "Les frais de retour sont à la charge du client, sauf produit défectueux.",
        ),
        "Garantie des appareils.pdf": (
            "Garantie : les appareils sont garantis deux ans, pièces et main-d'œuvre. La garantie "
            "ne couvre pas les chocs ni l'usure normale des filtres.",
            "Pour une réparation sous garantie, le client présente sa facture. Le délai de "
            "réparation est de quinze jours ouvrés. Aucun appareil de prêt n'est prévu.",
        ),
        "Offre entretien annuel.pdf": (
            "Offre d'entretien annuel : une visite par an et deux filtres, pour 95 euros. L'offre "
            "se souscrit à tout moment, même après l'achat.",
        ),
    },
    "guide": {
        "Procédure arrivée d'un salarié.pdf": (
            "Procédure d'arrivée, étapes à suivre : une semaine avant, le responsable demande le "
            "badge à l'accueil et l'ordinateur au service informatique, avec le formulaire A12.",
            "Le premier jour, le responsable accueille la personne, lui remet son badge et lui "
            "présente l'équipe. Elle signe la charte informatique avant toute connexion.",
            "Dans la première semaine, elle suit la formation à la sécurité, qui dure deux heures.",
        ),
        "Mode d'emploi des badges.pdf": (
            "Demande de badge, procédure : joindre une photo récente. Le badge est prêt en trois "
            "jours ouvrés. Sans photo, la demande est rejetée : c'est l'erreur la plus fréquente.",
            "Un badge perdu se signale le jour même à l'accueil.",
        ),
    },
    "meeting": {
        "Compte rendu du 3 novembre.pdf": (
            "Compte rendu, projet de déménagement. Décision du 3 novembre : le nouveau site est "
            "retenu, pour une entrée dans les lieux le 1er mars.",
            "Engagement : le service des achats demande trois devis de déménageurs avant le 20 "
            "novembre. Point en suspens : le nombre de places de stationnement.",
        ),
        "Compte rendu du 24 novembre.pdf": (
            "Compte rendu, projet de déménagement, 24 novembre. Deux devis sont arrivés, de 8 200 "
            "et 9 600 euros ; le troisième est attendu. Aucun choix n'est fait.",
            "Décision : le déménagement a lieu un week-end, pour ne pas arrêter le travail. Point "
            "en suspens : qui prévient les clients, et quand.",
        ),
        "Dossier du nouveau site.pdf": (
            "Dossier de projet : le nouveau site compte 62 postes de travail et trois salles de "
            "réunion. Le réseau informatique doit être installé avant le 15 février.",
            "Le budget voté pour le déménagement est de 12 000 euros, travaux non compris.",
        ),
    },
}
ANSWERS: Final[Mapping[str, Sequence[str]]] = {
    "contracts": ("Contrats de prestation de services", "Préavis, pénalités et durée"),
    "news": (),
    "letter": (
        "Garantie d'un appareil en panne",
        "Bonjour, mon appareil acheté il y a quatorze mois ne s'allume plus. Est-il encore "
        "garanti ? Combien de temps prend la réparation, et me prêtez-vous un appareil pendant ce "
        "temps ? Merci d'avance.",
    ),
    "guide": ("Préparer l'arrivée d'un nouveau salarié", "Un responsable d'équipe qui débute"),
    "meeting": (
        "Le déménagement des bureaux",
        "Choisir le déménageur, régler le stationnement, prévenir les clients.",
    ),
}


class TrialRefused(Exception):
    """The trial does not start, or stops before a launch: nothing more is paid."""


@dataclass(frozen=True)
class Outcome:
    example: str
    result: str  # the outcome of the run, or the name of what went wrong
    complete: bool
    sources: int
    calls: int
    cost_micros: int
    maximum_micros: int
    seconds: int


def maximums(entry: ModelEntry) -> dict[str, int]:
    """The most each example can cost on `entry`, in millionths of a dollar."""
    limits = Limits.from_settings(Settings.model_construct())  # the highest there are
    return {e["id"]: maximum_micros(entry, accepted(e).steps, limits) for e in EXAMPLES}


def run_trial(
    world: World,
    client: TestClient,
    entry: ModelEntry,
    folder: Path = RESULTS,
    *,
    cap_micros: int = TRIAL_CAP_MICROS,
) -> list[Outcome]:
    """Launch, once each, the examples that have no file in `folder`, on `entry`, until one is not
    complete. `client` is the browser of Carole in Acme, on an app that builds the models."""
    most = maximums(entry)
    if sum(most.values()) > cap_micros:
        raise TrialRefused(f"{dollars(sum(most.values()))} at most, {dollars(cap_micros)} agreed")
    to_play = [example for example in EXAMPLES if not file_of(folder, example).exists()]
    if not to_play:
        return []
    to_play.sort(key=lambda example: most[example["id"]])
    office = Office(world, world.carole)
    allow(world, entry.id)
    budget = office.used + sum(most[example["id"]] for example in to_play)
    world.set_spending_limit(world.acme, world.carole, budget)
    folder.mkdir(parents=True, exist_ok=True)
    outcomes: list[Outcome] = []
    for example in to_play:
        file = file_of(folder, example)
        outcomes.append(_play(office, client, entry, example, most[example["id"]], file))
        if not outcomes[-1].complete:
            break
    return outcomes


def file_of(folder: Path, example: Mapping[str, Any]) -> Path:
    return folder / f"{example['id']}.md"


def dollars(micros: int) -> str:
    return f"{micros / MICROS_PER_DOLLAR:.3f} $".replace(".", ",")


def _play(
    office: Office,
    client: TestClient,
    entry: ModelEntry,
    example: dict[str, Any],
    most: int,
    file: Path,
) -> Outcome:
    world, title = office.world, f"# {example['name']}\n\n"
    base = world.kb(example["suited_base"], world.acme, members={world.carole: "owner"})
    for name, passages in DOCUMENTS[example["id"]].items():
        world.indexed_document(base, passages, name=name)
    created = client.post(WORKFLOWS, json=sent(example, base.id))
    if created.status_code != 201:
        raise TrialRefused(f"{example['id']}: not created ({created.status_code})")
    workflow_id = created.json()["id"]
    path = f"{WORKFLOWS}/{workflow_id}"
    preview = client.get(f"{path}/launch")
    if preview.status_code != 200:
        raise TrialRefused(f"{example['id']}: cannot be launched ({preview.status_code})")
    offer = preview.json()
    announced = round(offer["max_cost_usd"] * MICROS_PER_DOLLAR)
    if offer["model"]["id"] != entry.id or announced > most:
        raise TrialRefused(f"{example['id']}: not the model or the maximum agreed to")
    body = {
        "model_id": entry.id,
        "fingerprint": offer["fingerprint"],
        "answers": list(ANSWERS[example["id"]]),
    }

    _create(file, f"{title}Lancé, issue inconnue. Ne pas rejouer sans un nouvel accord.\n")
    started = time.monotonic()
    final: dict[str, Any] | None = None
    try:
        result, final = _to_the_end(client, path, body)
    except Exception as error:
        result = type(error).__name__  # never what it says
    seconds = round(time.monotonic() - started)

    logged = [run for run in office.journal() if run["target_id"] == workflow_id]
    outcome = Outcome(
        example=example["id"],
        result=result,
        complete=final is not None and result == "answered" and not final["incomplete"],
        sources=0 if final is None else len(final["citations"]),
        calls=sum(run.get("model_calls", 0) for run in logged),
        cost_micros=sum(run.get("cost_micros", 0) for run in logged),
        maximum_micros=announced,
        seconds=seconds,
    )
    file.write_text(title + _report(world, outcome, final), encoding="utf-8")
    return outcome


def _create(file: Path, text: str) -> None:
    """Fails if the file exists: of two trials at the same time, one stops before its launch."""
    with file.open("x", encoding="utf-8") as created:
        created.write(text)


def _to_the_end(
    client: TestClient, path: str, body: dict[str, Any]
) -> tuple[str, dict[str, Any] | None]:
    """How the run ends, and its result if it has one. Each approval is given as it is shown."""
    response = client.post(f"{path}/runs", json=body)
    while response.status_code == 200:
        name, data = sse_events(response.text)[-2]  # `done` is the last one
        if name == "final":
            return data["outcome"], data
        if name != "approval":
            return data["code"], None
        response = approve(client, data)
    return response.json()["code"], None


def _report(world: World, outcome: Outcome, final: dict[str, Any] | None) -> str:
    facts = (
        f"- Issue : {outcome.result}{'' if outcome.complete else ' (non terminé)'}\n"
        f"- Durée : {outcome.seconds} s\n"
        f"- Appels au modèle : {outcome.calls}\n"
        f"- Coût : {dollars(outcome.cost_micros)}, maximum {dollars(outcome.maximum_micros)}\n"
    )
    if final is None:
        return facts
    sources = "".join(
        f"- [{found['n']}] {found['document_name']} : {_passage(world, found['chunk_id'])}\n"
        for found in final["citations"]
    )
    return f"{facts}\n## Résultat\n\n{final['text']}\n\n## Sources\n\n{sources}"


def _passage(world: World, chunk_id: str) -> str:
    """Its text, which no result carries (spec 026)."""
    query = "SELECT text FROM chunks WHERE organization_id = %s AND id = %s"
    (found,) = world.query(world.acme, query, world.acme, chunk_id)
    return str(found["text"])
