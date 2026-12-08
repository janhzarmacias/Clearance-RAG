---
id: ING-009
title: "Estándares de diseño de API"
department: ingenieria
classification: interno
allowed_roles: [ingenieria, admin]
---

## Estilo
Las API internas son REST con JSON y se documentan con OpenAPI.

## Versionado
La versión va en la ruta. Una versión anterior se mantiene 6 meses después de publicar la nueva.

## Errores
Los errores siguen el formato de detalles de problema y nunca incluyen trazas internas.

## Límites
El límite por defecto es de 100 solicitudes por minuto por cliente.
