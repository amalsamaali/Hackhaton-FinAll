# Prompts prêts à l'emploi pour Trae

Copier-coller un prompt à la fois. Remplacer ce qui est entre [crochets].

---

## 1. Premier message (à envoyer en ouvrant le projet)

```
Lis README.md et .trae/rules/project_rules.md. Résume-moi en 5 lignes le projet,
l'architecture et la façon de lancer la démo. Ne modifie aucun fichier.
```

## 2. Vérifier que tout marche

```
Lance dans le terminal (dans le dossier du projet, avec .venv activé) :
  python check_demo.py
Montre-moi le résultat. Si une ligne est en ❌, explique la cause en 2 phrases et
propose la correction minimale. NE CORRIGE RIEN sans ma validation.
```

## 3. Ajouter ou modifier une fonctionnalité

```
OBJECTIF : [ce que je veux, en une phrase]
POURQUOI : [quel besoin du jury ou de Baya ça couvre]
CE QUE JE VEUX VOIR : [l'écran concerné : téléphone (mobile/index.html) ou agent (agent.py)]

CONTRAINTES :
- Respecte .trae/rules/project_rules.md (charte Olivier et lumière, une phrase par
  écran, aucun nom de sponsor, l'IA ne refuse jamais).
- Modification minimale ; ne casse pas le parcours de Baya ni le scénario fraude.

ÉTAPES :
1. Explique-moi l'idée et les fichiers touchés en 5 lignes. ATTENDS MON ACCORD.
2. Code.
3. Lance python check_demo.py (DEMO PRETE attendu).
4. Dis-moi exactement comment tester (localhost:8000 et localhost:8600).
```

## 4. Corriger un bug

```
OBJECTIF : corriger cette erreur : [coller le message complet]
CONTEXTE : elle arrive quand je [action exacte, écran].
Explique la cause en 2 phrases, propose la correction minimale, ATTENDS MON ACCORD,
puis corrige et dis-moi comment vérifier.
```

## 5. Changer un texte en darija

```
Dans darija.py (et/ou dans mobile/index.html pour les phrases courtes), remplace
"[texte actuel]" par "[nouveau texte]". Garde ar / tr / fr cohérents.
Montre-moi l'avant / après et attends mon accord. Ensuite, dis-moi s'il faut
régénérer la voix (python generate_voices.py — jamais avec --force).
```

## 6. Le téléphone ne s'ouvre pas

```
J'ai lancé bash lancer_demo.sh mais le téléphone n'arrive pas à ouvrir
http://[adresse]:8000. Aide-moi étape par étape : vérifier l'adresse IP du Mac,
le pare-feu macOS, le Wi-Fi, et la solution du partage de connexion du téléphone.
Ne modifie aucun fichier.
```
