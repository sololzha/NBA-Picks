# NBA Picks 2026-2027

Tableau de bord local pour les prévisions NBA, les scores ESPN et l’analyse des cotes pré-match.

## Démarrage Windows

Depuis le dossier du projet, avec Python 3.11 installé :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8005
```

Ouvrir http://127.0.0.1:8005. Après installation, les fichiers VBS lancent le tableau de bord depuis leur propre dossier.

## Lire les résultats

- Le tableau affiche tous les matchs de la journée NBA, avec les horaires de Paris. Le menu permet de parcourir les sept journées suivantes. Les picks sont visibles à partir de 24 h avant le coup d’envoi.
- Dans le menu Journée NBA, Historique · veille compare les derniers picks archivés avant le match au score final. L’over/under suit la marge sélectionnée.
- Chaque carte pré-match affiche un vainqueur et un over/under, ainsi que leurs probabilités estimées. Le classement suit la probabilité du vainqueur par défaut. Le menu permet de classer par probabilité de l'over/under.
- Le sélecteur Over/under ajuste la ligne du modèle de 0, 5 ou 10 points et affiche la probabilité pour ce seuil. La référence de départ utilise les 250 derniers totaux. Une ligne bookmaker disponible apparaît avec sa cote dans la même carte.
- Les taux du bandeau proviennent du backtest sur les données de 2026-2027 disponibles au moment de la dernière évaluation. Le taux over/under porte sur la ligne de référence ajustée selon la marge sélectionnée. Les matchs en cours ou terminés affichent la prévision lorsqu'elle a été enregistrée avant le coup d'envoi.

L'application génère les picks au démarrage et actualise les résultats et les prévisions pendant que le serveur tourne. La page relit les picks chaque minute, le serveur relance le calcul entre deux synchronisations et tente de mettre à jour les blessures et les cotes toutes les 15 minutes. Pour les cotes, configurer la variable d'environnement Windows `HOOPS_API_KEY`, puis relancer le serveur. Voir [AUTOMATION.md](AUTOMATION.md).

Sources des résultats NBA et attribution dans [data/SOURCE.md](data/SOURCE.md).
