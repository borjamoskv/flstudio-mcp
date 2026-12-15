# Contraluz · Nueve agentes para FL Studio

La herramienta MCP `fl_club_nueve` produce una versión extendida de progressive house melódico en fa sostenido menor a 126 BPM. El arreglo tiene 128 compases en 4/4 y dura 4 min 03,81 s. La semilla y la idea de entrada permiten variar la interpretación. La forma, el tempo y la paleta de instrumentos están definidos en el código.

## Ejecución

Prepara el [servidor y las dependencias de audio](../README.md#servidor), con FFmpeg en el PATH y `FL_CLUB_SESSION` apuntando a una carpeta existente. Reserva unos 4 GB libres de espacio de trabajo además de los pesos. Los WAV finales ocupan unos 1,36 GB. En una CPU de cuatro núcleos la producción con pesos locales tardó unos dos minutos. Configura el tiempo de espera del cliente con margen suficiente para la máquina.

Para generar una idea en CPU, sigue también la [instalación de PhraseLDM y PhraseVAE](../README.md#phraseldm-y-phrasevae-en-cpu). El proceso de inferencia lee los pesos locales sin descargarlos durante la llamada. Con el servidor nativo iniciado, envía estos parámetros a `tools/call` desde el cliente MCP.

```json
{
  "name": "fl_club_nueve",
  "arguments": {
    "destino": "Contraluz",
    "semilla": 1731,
    "pasos": 256,
    "lufs": -10.5
  }
}
```

Para trabajar con una idea propia, coloca un archivo MIDI en la sesión. Esta variante omite la inferencia y funciona sin PyTorch. El agente de composición busca un motivo de dos compases y adapta su contorno a la armonía del tema. Usa una melodía en 4/4 con alturas distintas. La instrumentación y la estructura originales se sustituyen por las del arreglo.

```json
{
  "name": "fl_club_nueve",
  "arguments": {
    "destino": "Variacion",
    "midi": "Ideas/frase.mid"
  }
}
```

| Argumento | Significado |
|---|---|
| `destino` | Carpeta nueva relativa a la sesión. Se rechazan destinos ocupados. |
| `semilla` | Entero de 0 a 2147483647. Predeterminado 1731. |
| `pasos` | De 2 a 1000 pasos de difusión. Predeterminado 256. Se omite la difusión al facilitar un MIDI. |
| `lufs` | Objetivo entre −18 y −9 LUFS. Predeterminado −10,5. El margen de pico y la reducción máxima de ganancia pueden limitar la sonoridad alcanzada. |
| `midi` | Opcional. Archivo .mid o .midi de hasta 2 000 000 bytes en la sesión. |

## Los nueve agentes

El coordinador distribuye trabajos de composición y síntesis entre cuatro hilos y respeta las dependencias. El bombo debe completarse antes de calcular la envolvente del bajo. El registro `SWARM.json` contiene las decisiones, las duraciones y el resultado de cada agente. Solo la composición usa modelos neuronales.

| Agente | Trabajo |
|---|---|
| 1 · Dirección | Fija armonía y rejilla. Sintetiza el pad y el arpegio. |
| 2 · Composición | Analiza el MIDI generado o aportado. Crea el motivo, su respuesta y el eco. |
| 3 · Bombo | Compara tres diseños de bombo y elige una toma. |
| 4 · Bajos | Detecta los ataques del bombo y adapta el subgrave y el bajo medio. |
| 5 · Percusión | Distribuye acentos, swing y variaciones entre cinco pistas. |
| 6 · Arreglo | Define ocho secciones y genera las transiciones. |
| 7 · Mezcla | Equilibra niveles, comprueba la polaridad del grave y exporta las pistas procesadas. |
| 8 · Mastering | Controla el estéreo del grave y los picos, limita con detección a 4× y aplica dither TPDF. |
| 9 · Auditoría | Verifica espectro, recorte, pico real, graves en mono, formatos y suma de las pistas. |

El coordinador publica el directorio final una vez completadas las comprobaciones. Revisa `avisos` si el estado es `VERIFICADO_CON_AVISOS`. Los controles automáticos no certifican la escucha en un equipo de club.

## Importación

- Crea una sesión vacía en FL Studio a 126 BPM y 44,1 kHz. Importa los 14 archivos de `Pistas/` en carriles separados desde el compás 1. Conserva los silencios, la duración original y la ganancia unitaria. El sidechain ya está aplicado.
- Desactiva los efectos predeterminados del máster. Alterna la suma con `Mezcla.wav` para comprobarla. Los WAV de pistas y mezcla usan coma flotante de 32 bits. `Master_24.wav` es la versión estéreo en PCM de 24 bits.
- `Contraluz.mid` conserva la partitura a 960 pulsos por negra. `MIDI/` contiene las 12 partes separadas. Asigna instrumentos en FL Studio para editarlas. El eco y las transiciones solo tienen audio.
- `Secciones.csv` marca los cambios y `Plan.json` guarda la estructura. `Fuente/` conserva la idea de entrada. `Auditoria.json` contiene las mediciones y las huellas SHA-256 de los WAV.

La herramienta funciona con el DAW cerrado y no crea ni modifica proyectos FLP. El procesamiento de mezcla y mastering es DSP local, sin Diff2Mix ni ITO-Master. Revisa los derechos de la idea MIDI o de los pesos de [PhraseLDM](https://huggingface.co/LongshenOu/phrase-ldm-lencond), [PhraseVAE](https://huggingface.co/LongshenOu/phrase-vae) y su [tokenizador](https://huggingface.co/LongshenOu/phrase-vae-tokenizer) antes de un lanzamiento comercial.
