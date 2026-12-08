---
id: ING-005
title: "Arquitectura de la plataforma de rastreo"
department: ingenieria
classification: interno
allowed_roles: [ingenieria, admin]
---

## Componentes
La plataforma de rastreo recibe eventos de los dispositivos de los repartidores, los publica en una cola y los procesa con un servicio que actualiza PostgreSQL.

## Consulta pública
La página de rastreo lee de una réplica de solo lectura con una caché de 60 segundos.

## Volumen
El pico observado es de 900 eventos por segundo durante noviembre.

## Dependencias críticas
La cola de eventos y el servicio de geocodificación externo son las dependencias que pueden detener el flujo.
