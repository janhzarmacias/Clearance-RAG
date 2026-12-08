---
id: ING-002
title: "Proceso de despliegue a producción"
department: ingenieria
classification: interno
allowed_roles: [ingenieria, admin]
---

## Ventanas
Los despliegues a producción se hacen los martes y jueves entre las 10:00 y las 15:00.

## Congelamiento
Hay un congelamiento de cambios del 15 de diciembre al 5 de enero por temporada alta. Solo se permiten correcciones de incidentes.

## Estrategia
Se usa despliegue gradual: 5 % del tráfico durante 30 minutos antes de pasar al 100 %.

## Reversión
Si la tasa de errores supera el 1 %, el despliegue se revierte automáticamente.
