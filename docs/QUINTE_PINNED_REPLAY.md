# Recette de relecture hors ligne

Depuis la racine de la branche de preuve, utiliser Python 3.12 avec les dépendances
du moteur installées hors des deux répertoires. Utiliser un clone Git complet,
un processus neuf et des chemins locaux de confiance.

```sh
git worktree add --detach ../shadow-proof-pin a309b99153aec76bd9dd88c131232d0857ee527f
python -B -m unittest discover -s tests -p 'test_quinte_*.py'
python -I -B tests/integration_quinte_pin.py ../shadow-proof-pin -v
```

Le dernier test est distinct de la CI standard en clone superficiel. Seuls les
transports et les données sont simulés. Il construit un gel et un règlement en
mémoire et en répertoire temporaire avec les fonctions du moteur, appelle
`verify`, inverse l'arrivée et recalcule le document et son empreinte.
Le rejet doit porter sur le champ officiel lors de la réconciliation.
Un checkout 7067f6246a716ebaad3606e468ce9b63c58bf6d3 à la place du pin
doit échouer dès le contrôle de HEAD. Le lecteur du pin fournit déjà les
méthodes nécessaires. Ne pas superposer le code de #26.

## Recette privée future après autorisation distincte

Utiliser un lanceur privé externe avec `python -I -B`, dans un environnement
de confiance sans modules préchargés du projet. Fournir au lanceur les chemins
absolus du projet et du worktree propre, puis les paramètres privés issus du
coffre et du registre. Aucun jeton dans les arguments. Exemple de corps du
lanceur pour une course déjà réglée, sans appel à la fonction d'inscription.

```python
import sys
from datetime import datetime, timezone
sys.path.insert(0, project_path)
from scripts.quinte_proof import require_engine, verify
from scripts.quinte_enrollment import Enrollment
sys.path.insert(0, pin_path)
require_engine()
from app.shadow_journal import ShadowJournal
from app.pmu_archive_reader import ArchiveReader, SnapshotRef
from app.quinte_cohort import programme_status, PRE_START
require_engine()
enrollment = Enrollment(ShadowJournal(url, read_token), ArchiveReader(url, read_token),
                        SnapshotRef, programme_status, PRE_START, day,
                        lambda: datetime.now(timezone.utc))
binding = verify(enrollment, cycle_sha, meeting, race)
```

Le jour est au format ISO, la réunion et la course sont des entiers.
Garder le résultat et les exceptions en privé. Une erreur ou une preuve
incomplète suspend la recette. Seuls état et compte agrégés sont publiables.
La révision contrôlée concerne la relecture locale. Elle ne prouve pas la
révision du producteur historique du gel. Exiger séparément cette attestation
et la lignée des dérivations avant toute décision de crédit. Aucun entraînement.
