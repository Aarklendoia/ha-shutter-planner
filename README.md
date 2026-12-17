# Shutter Planner

Une intégration Home Assistant qui décide, **volet par volet**, de la position de
vos volets roulants, et dit pourquoi : nuit, lumière du soir, chaleur, apports
solaires, absence.

> **Cette version se contente d'observer.** Elle expose ses décisions en capteurs
> et ne pilote rien : comparez-les d'abord avec ce que vous auriez fait.

*[English summary below](#english).*

## Les règles

Pour chaque volet, la première règle qui s'applique l'emporte :

| Raison | Position | Quand |
|---|---|---|
| Nuit | fermé | avant l'ouverture du matin, après le crépuscule, après la fermeture générale |
| Soirée | au choix | du crépuscule à la fermeture générale, pour laisser passer un chat par exemple |
| Absence : soleil sur la fenêtre | position chaleur | l'été, personne à la maison |
| Absence : apport solaire | ouvert | l'hiver, quand le soleil donne vraiment sur la fenêtre |
| Absence : isolation | fermé | l'hiver, sinon |
| Gardé ouvert | ouvert | un store banne est déployé, par exemple |
| Ombrage d'été | position chaleur | toute la journée, l'été, pour les volets choisis |
| Protection contre la chaleur | position chaleur | soleil sur la fenêtre, et pièce trop chaude ou journée chaude prévue |
| Jour | ouvert | le reste du temps |

- Les **pièces de vie** s'ouvrent avec l'aube, mais pas avant une heure donnée ;
  les **chambres** à heure fixe.
- Un volet protégé de la chaleur le reste jusqu'à 1 °C sous le seuil, même si un
  nuage passe.
- L'hiver, le soleil est le bienvenu : seule une pièce vraiment trop chaude est
  protégée.
- La **saison** vient du maximum prévu dans la journée ; elle peut être imposée
  avec le sélecteur *Choix de la saison*.

## Installation

Ajoutez `https://github.com/Aarklendoia/ha-shutter-planner` au Marketplace de Home
Assistant (*Paramètres → Marketplace*, à partir de 2026.11) ou, avant, à HACS en
dépôt personnalisé (catégorie *Intégration*). Redémarrez, puis ajoutez
l'intégration **Shutter Planner**.

1. **La maison** : météo, absence, horaires et seuils.
2. **Les façades** : leur orientation et, si vous en avez, un capteur de luminosité
   ou la production de panneaux orientés du même côté. Sans capteur, la couverture
   nuageuse de la météo sert à savoir si le soleil brille.
3. **Les volets** : leur façade, leur pièce et les règles qui les concernent.

## Les entités

- Par volet : la **position voulue** (en %) et la **raison**.
- Pour la maison : la **saison**, le **maximum prévu** et le **choix de la saison**.

## Limites

- Rien n'est piloté, et les manœuvres faites à la main ne sont pas vues : ce sera
  l'objet de la version suivante.
- La fermeture générale doit avoir lieu avant minuit.

## Développement

```sh
pip install -r requirements_test.txt ruff
ruff check . && ruff format --check .
pytest
```

Les règles sont dans `custom_components/shutter_planner/engine.py`, sans aucune
dépendance à Home Assistant.

## English

**Shutter Planner** is a Home Assistant integration that decides where each roller
shutter should be, and says why: night, evening light, heat, solar gain, absence.
Each facade has its orientation and, optionally, a light sensor or solar panels to
tell whether the sun really shines on it; each shutter has its room, its position
against the heat and its exceptions (a sunshade, an awning, a gap for the cat).

**This version only observes**: it exposes the position wanted and the reason as
sensors and drives nothing. Shutters moved by hand are not seen yet.
