# What's new in Amadeus DMX

<!--
The apps show this file in their What's New window, the first time they start after an update, and the release
puts its version's part at the top of the GitHub release (tools/release_notes.py).

- One part per version, newest first: `## 1.12.0`. Write what changed under `## Unreleased`: the release names it
  after its tag. A release with no part of its own gets one made from its merge commits.
- One line per change, `- `, written for the people who use the app, not for us. **Bold** works.
- A line that starts with **Mac:** or **Windows:** shows on that system only (without the label).
- `### Español` under a version: the same lines in Latin American Spanish, for the Windows app in Spanish.
-->

## Unreleased

- **Windows:** **Songs** now shows your **VirtualDJ** *History*, keeps your lists in VirtualDJ's order, names subfolders properly and opens older playlists with accented names.
- **Windows:** **Songs** now says on each row why a song is unavailable, including a drive that isn't connected, and flags files it can't open and preparation that's out of date.
- **Windows:** preparing a supported song adds an Amadeus ID to the music file. Your section edits, genre, analysis, instruments and shows follow that ID when you move, rename or retag the song. An independent copy gets its own ID; songs prepared earlier may need preparing again.
- **Windows:** choose **Verse 2**, **Instrumental 2** and **Middle** in the song editor for their own lighting feel.
- **Instrumental** sections now have a groovy lighting feel that's less full than a groove.
- **Windows:** the song editor shows and snaps to a supported **VirtualDJ** beatgrid, which also times the lights by default. Switch lighting back to Amadeus analysis in *Settings › Integrations*. Fluid grids fall back to Amadeus for now.
- **Windows:** edit song sections all the way to the beginning and end of the waveform. Outside the analysed beatgrid, split and move sections freely.
- Saved sections near the beginning or end of a song now change the lights only over their chosen intervals.
- **Windows:** before preparing or retrying songs, see an estimate of instrument-cache space and available space, with warnings when information is missing.
- Generated timecode shows for different songs with the same filename no longer overwrite one another. Existing shows are kept, and a new show is generated on first use.
- **Windows:** **Songs** now flags incomplete preparation caches and older analysis versions so you know when to prepare them again.
- **Windows:** see preparation progress beside each song, review all preparation errors and retry only failed or stopped steps.
- **Windows:** recover a song's independent section edits after moving or renaming an identical file, without removing the original edits.
- **Windows:** the sidebar shows song preparation, audio-reading and instrument-separation progress, plus song loading and saving activity.
- **Windows:** pressing Ctrl+S in the song editor shows when saving finishes, or explains if it failed.
- **Windows:** in the song editor, make a copy's section edits independent or return to the shared sections.
- **Windows:** the **VirtualDJ** beatgrid keeps being used after Amadeus adds its ID to a song.
- **Windows:** **Songs** now loads each song's genre in the list as it becomes available, refreshes estimates after preparation and keeps identical copies in sync. Background loading pauses during a show or preparation.
- **Windows:** the song editor and opened genre picker show an offline estimate of the automatic genre, or say when it is unknown or not yet analysed.
- **Prechorus** and **Instrumental** are now lighting sections of their own, so those song sections keep their names in the show.
- **Windows:** older song analyses refresh when needed so you can save edited song sections.
- **Windows:** choose a song's genre or return it to automatic from **Songs** or the song editor. Identical copies share the choice.
- **Saved changes apply during a show:** section and genre changes, and new VirtualDJ beatgrids, are used the next time you load the song. No need to restart the show.
- **Windows:** the song editor follows the playhead while zoomed in. Scrolling or dragging a section boundary pauses following; use *Follow playhead* to turn it back on.
- **Windows:** Space now plays or pauses a song throughout the editor instead of activating a focused button.
- **Windows:** fixed a crash that could occur when leaving the song editor.
- **Windows:** save song-section edits with Ctrl+S, or choose whether to save when leaving the editor. Ctrl+scroll zooms the waveform; drag it to seek, use Space to play or pause and Shift+Space to return to the start.
- **Windows:** coloured lines on the waveform mark song-section changes, making them easier to see alongside the beatgrid.
- **Windows:** edit song sections from their right-click menu: change types, add custom display names, split, merge, analyse selected audio again or reset to the original analysis. Shift-click selects a range, and Ctrl+Z / Ctrl+Y undo and redo changes.
- **Windows:** drag song-section boundaries to move them, snapping to available analysed beats. Beat and bar lines appear on the waveform as you zoom; edits apply the next time the song loads.
- **Windows:** double-click a song on **Songs** to preview its waveform, listen and seek, and zoom in on its analysed sections, shown with their names and colours. Labels are an offline preview and may differ from the live show.
- **Windows:** browse **VirtualDJ** databases, virtual folders and saved playlists on the **Songs** page, and prepare available tracks without changing your VirtualDJ library. Missing and unsupported tracks remain visible.
- **Windows:** prepare audio analysis and separated instruments offline for selected songs or all songs directly in a folder. Download the instrument model once while online; no light show is generated.
- **Windows:** select songs on the **Songs** page and choose *Analyse selected audio* to prepare just their audio analysis offline, without separating instruments or generating a light show.
- **Windows:** the **Songs** page shows icons for whether audio analysis and separated instruments are in the cache for each song. Use *Refresh* to check again.
- **Windows:** save favourite folders on the **Songs** page for quick access. Right-click a folder or use the star to add or remove it.
- **Windows:** the new **Songs** page lets you browse folders on this computer and see their audio files.
- **Windows:** the decks' track cards no longer rebuild whenever analysis progress changes, reducing flicker.
- Amadeus DMX has a new license, the **PolyForm Shield License 1.0.0**: it stays free for everyone, gigs and paid events included, and you may still change and share it, but nobody may sell it or offer a product that competes with it. Versions up to 1.12.1 stay under the MIT license.
- The apps no longer include Ableton Link. **djay Pro 6** sends its decks itself (*OSC output*) and is exact without it; with djay Pro 5 on SYNC the lights now follow djay's clock, a little looser.
- A streamed track (Spotify) whose first copy turned out to be another version no longer stays lit from that version, seconds beside the music, after the right copy is in: the show switches to the right one. **djay Pro** and **VirtualDJ**.
- **Amadeus Link** follows **djay Pro 6** through its *OSC output*: switch on OSC in djay's Advanced settings (on a Mac: *Enable OSC*), and start it if its status says stopped. On a Mac it no longer asks for the Accessibility permission; that is only for djay Pro 5, or djay without a Pro subscription.
- **Amadeus Link:** a streamed track (Spotify) you load in **djay Pro** for the first time reaches the lighting computer as soon as it is on a deck, not only once it plays: its show is ready in time.
- **Amadeus Link** can fetch the copies of streamed tracks (Spotify) itself, on the DJ laptop, and send them to the lighting computer: switch on *Light streamed tracks* in Link. The lighting computer then needs no setting and no internet for them. Off by default.
- The pairing code is remembered: Amadeus Link keeps its code until you press *New Code*, and *Start with a DJ Laptop…* fills in the last DJ laptop and its code.
- With a DJ laptop, a deck whose track is still on its way is lit on its tempo meanwhile, and one bad moment on the connection no longer leaves the show waiting for the DJ laptop.
- Two songs on the decks: the one that **plays** goes first now, for its copy (Spotify) as well as its show, in Amadeus DMX and in Amadeus Link. Songs that left the decks no longer keep the playing one waiting on the lights of its tempo, sometimes for minutes on a slower computer.
- **Amadeus Link** shows every deck in its window: a long title no longer hides the deck below it.
- **djay Pro:** a track that was already on a deck, not played yet, when you start Amadeus Link or the show is found right away; before, you had to press play or load it again. On a Mac this needs the Accessibility permission.
- **Mixxx:** the lights keep steadier time with the music. Mixxx gives its position only 15 times a second, which made the show's clock jump a little back and forth; it now runs evenly in between. In Amadeus DMX and in Amadeus Link.
- **Windows:** starting a show with **Mixxx** says so when the MIDI port it needs isn't there yet, with *Get loopMIDI* and the guide, and Mixxx no longer has to be opened once before its *Amadeus DMX* mapping can be put in place.
- **Windows:** the screen stays on while a show runs.
- **Windows:** a show with **djay Pro** on the same computer starts again when Amadeus DMX is installed for all users: it used to stop right away with an error.
- **Windows:** choosing **djay Pro** on the same computer tells you first what it needs: a Pro subscription and its *OSC output* (the free version of djay 6 can't be followed). While the show waits, it says what djay is doing and what to switch on.
- A show that stops on an error says so in plain words, with what to do next. The technical details are on the *Engine* page.
- The decks' grey instruments icon says when **Instrument analysis** isn't installed: click it to install it.
- **Windows:** tracks with a very long name (a live recording that names every performer) get their own show: they used to stay on the simple lights, with no copy or no analysis.
- When Amadeus can't tell a track's genre, it says *Genre unknown* and plays the everyday show, instead of guessing from the tempo (hardstyle came out as psytrance or cinematic, pop as house).
- **Genre recognition** is a small download of its own (about 20 MB): it hears what kind of music plays, so every genre gets its own show, also a pop or rock song in the middle of a techno set. The Show page offers it while it isn't installed, and the optional packs now come first in Settings › General.
- **Windows:** installing *Instrument analysis* no longer fails at its last step on some computers, with a certificate error. An install that fails now says why.
- When a set's decision model is OpenAI but the computer has no API key, the rule-based director lights the tracks and the Show page says so. Before, preparing every track ended in an error and its *AI* icon stayed at work.
- The title of a streamed track that Amadeus lights from a copy no longer ends in a code.
- **Send Feedback** adds the log's last errors to a problem report. You can see them before you send it, and leave them out.
- On a slower computer, a track's own show is ready much sooner while a show runs: preparing it no longer competes with the lights. A deck says *Writing the show* while that is going on.
- When a set's decision model is OpenAI but there is no API key, each track is prepared once instead of twice.
- The decks of a show that stopped no longer stay on screen, also when you play a file next.
- The director menu in the toolbar follows a decision model you choose in *Settings*, and no longer says *Rules* before it knows the set's own.
- **Windows:** the *Perform Only* button beside the warning about the 3D stage is no longer cut off.

### Español

- **Windows:** **Canciones** ahora muestra tu *Historial* de **VirtualDJ**, mantiene tus listas en el orden de VirtualDJ, nombra bien las subcarpetas y abre listas antiguas con nombres acentuados.
- **Windows:** **Canciones** ahora indica en cada fila por qué una canción no está disponible, incluso si la unidad no está conectada, y marca los archivos que no puede abrir y las preparaciones desactualizadas.
- **Windows:** preparar una canción compatible agrega un ID de Amadeus al archivo de música. Tus cambios de secciones, el género, el análisis, los instrumentos y los shows siguen ese ID si mueves, renombras o cambias las etiquetas de la canción. Una copia independiente recibe su propio ID; las canciones preparadas antes pueden necesitar prepararse de nuevo.
- **Windows:** elige **Verso 2**, **Instrumental 2** y **Parte central** en el editor de canciones para darles su propio estilo de iluminación.
- Las secciones **Instrumental** ahora tienen un estilo rítmico de iluminación menos intenso que una sección de ritmo.
- **Windows:** el editor de canciones muestra y se ajusta a una cuadrícula de pulsos compatible de **VirtualDJ**, que también marca el ritmo de las luces por defecto. Vuelve al análisis de Amadeus en *Configuración › Integraciones*. Por ahora, las cuadrículas fluidas usan el análisis de Amadeus.
- **Windows:** edita secciones hasta el principio y el final de la forma de onda. Fuera de la cuadrícula de pulsos analizada, divide y mueve secciones libremente.
- Las secciones guardadas cerca del principio o del final de una canción ahora cambian las luces solo durante los intervalos elegidos.
- **Windows:** antes de preparar canciones o reintentar su preparación, consulta una estimación del espacio para la caché de instrumentos y del espacio disponible, con avisos cuando falte información.
- Los shows de timecode generados para canciones distintas con el mismo nombre de archivo ya no se sobrescriben. Los shows existentes se conservan y se genera uno nuevo al usarlos por primera vez.
- **Windows:** **Canciones** ahora señala las cachés de preparación incompletas y las versiones anteriores del análisis para que sepas cuándo preparar de nuevo.
- **Windows:** ve el progreso de preparación junto a cada canción, revisa todos los errores y reintenta solo los pasos fallidos o detenidos.
- **Windows:** recupera los cambios independientes de secciones de una canción después de mover o renombrar un archivo idéntico, sin eliminar los cambios originales.
- **Windows:** la barra lateral muestra el progreso de preparación de canciones, lectura de audio y separación de instrumentos, además de la carga y el guardado de canciones.
- **Windows:** al presionar Ctrl+S en el editor de canciones, verás cuándo termina el guardado o por qué falló.
- **Windows:** en el editor de canciones, haz independientes los cambios de secciones de una copia o vuelve a las secciones compartidas.
- **Windows:** la cuadrícula de pulsos de **VirtualDJ** se sigue usando después de que Amadeus agrega su ID a una canción.
- **Windows:** **Canciones** ahora carga el género de cada canción en la lista a medida que está disponible, actualiza las estimaciones después de prepararlas y mantiene sincronizadas las copias idénticas. La carga en segundo plano se pausa durante un show o la preparación.
- **Windows:** el editor de canciones y el selector de género abierto muestran una estimación sin conexión del género automático, o indican si es desconocido o aún no se ha analizado.
- **Pre-coro** e **Instrumental** ahora son secciones de iluminación propias, así que conservan sus nombres en el show.
- **Windows:** los análisis anteriores de canciones se actualizan cuando es necesario para que puedas guardar las secciones editadas.
- **Windows:** elige el género de una canción o vuelve al modo automático desde **Canciones** o el editor. Las copias idénticas comparten la elección.
- **Los cambios guardados se aplican durante un show:** los cambios de secciones y género, y las nuevas cuadrículas de VirtualDJ, se usan la próxima vez que cargas la canción. No hace falta reiniciar el show.
- **Windows:** el editor de canciones sigue el cursor de reproducción al ampliar. Al desplazarte o arrastrar un límite de sección, deja de seguirlo; usa *Seguir reproducción* para activarlo de nuevo.
- **Windows:** Espacio ahora reproduce o pausa una canción desde cualquier parte del editor en lugar de activar el botón seleccionado.
- **Windows:** se corrigió un cierre inesperado que podía ocurrir al salir del editor de canciones.
- **Windows:** guarda los cambios de las secciones con Ctrl+S o elige si quieres guardarlos al salir del editor. Ctrl+rueda amplía la forma de onda; arrástrala para cambiar de posición, usa Espacio para reproducir o pausar y Mayús+Espacio para volver al inicio.
- **Windows:** las líneas de colores en la forma de onda marcan los cambios de sección junto a la cuadrícula de pulsos.
- **Windows:** edita secciones de canciones desde el menú de clic derecho: cambia tipos, agrega nombres personalizados, divide, une, vuelve a analizar el audio seleccionado o restablece el análisis original. Con Mayús y clic seleccionas un rango; Ctrl+Z / Ctrl+Y deshacen y rehacen cambios.
- **Windows:** arrastra los límites de las secciones para moverlos y ajustarlos a los pulsos analizados disponibles. Las líneas de pulsos y compases aparecen en la forma de onda al ampliar; los cambios se aplican la próxima vez que se cargue la canción.
- **Windows:** haz doble clic en una canción de **Canciones** para ver su forma de onda, escucharla, cambiar de posición y ampliar sus secciones analizadas, con sus nombres y colores. Las etiquetas son una vista previa sin conexión y pueden diferir del show en vivo.
- **Windows:** explora bases de datos, carpetas virtuales y listas guardadas de **VirtualDJ** en la página **Canciones**, y prepara los tracks disponibles sin cambiar tu biblioteca de VirtualDJ. Los tracks faltantes o incompatibles siguen visibles.
- **Windows:** prepara sin conexión el análisis de audio y los instrumentos separados de las canciones seleccionadas o de todas las canciones directamente dentro de una carpeta. Descarga el modelo de instrumentos una vez mientras estás conectado; no se genera un show de luces.
- **Windows:** selecciona canciones en la página **Canciones** y elige *Analizar el audio seleccionado* para preparar solo su análisis de audio sin conexión, sin separar instrumentos ni generar un show de luces.
- **Windows:** la página **Canciones** muestra iconos que indican si el análisis de audio y los instrumentos separados de cada canción están en caché. Usa *Actualizar* para volver a verificar.
- **Windows:** guarda carpetas favoritas en la página **Canciones** para acceder a ellas rápidamente. Haz clic derecho en una carpeta o usa la estrella para agregarla o quitarla.
- **Windows:** la nueva página **Canciones** te permite explorar las carpetas de esta computadora y ver sus archivos de audio.
- **Windows:** las tarjetas de los tracks en los decks ya no se vuelven a dibujar completas cada vez que cambia el progreso del análisis, lo que reduce el parpadeo.
- Amadeus DMX tiene una nueva licencia, la **PolyForm Shield License 1.0.0**: sigue siendo gratis para todos, también en eventos pagados, y todavía puedes cambiarlo y compartirlo, pero nadie puede venderlo ni ofrecer un producto que compita con él. Las versiones hasta la 1.12.1 siguen bajo la licencia MIT.
- Las apps ya no incluyen Ableton Link. **djay Pro 6** envía sus decks por sí mismo (*OSC output*) y es exacto sin él; con djay Pro 5 en SYNC las luces ahora siguen el reloj de djay, un poco menos ajustadas.
- Un track en streaming (Spotify) cuya primera copia resultó ser otra versión ya no sigue iluminado con esa versión, segundos fuera de la música, cuando ya llegó la copia correcta: el show cambia a la correcta. **djay Pro** y **VirtualDJ**.
- **Amadeus Link** sigue a **djay Pro 6** por su *OSC output*: activa OSC en los ajustes avanzados de djay (en una Mac: *Enable OSC*), e inícialo si su estado dice que está detenido. En una Mac ya no pide el permiso de Accesibilidad; ese es solo para djay Pro 5, o djay sin suscripción Pro.
- **Amadeus Link:** un track en streaming (Spotify) que cargas en **djay Pro** por primera vez llega a la computadora de iluminación apenas está en un deck, no solo cuando suena: su show está listo a tiempo.
- **Amadeus Link** puede descargar por sí mismo las copias de los tracks en streaming (Spotify), en la laptop del DJ, y enviarlas a la computadora de iluminación: activa *Light streamed tracks* en Link. Así la computadora de iluminación no necesita ningún ajuste ni internet para ellos. Desactivado por defecto.
- El código de emparejamiento se recuerda: Amadeus Link conserva su código hasta que presionas *New Code*, y al iniciar con la laptop de un DJ ya aparecen la última laptop y su código.
- Con la laptop de un DJ, un deck cuyo track todavía está en camino se ilumina mientras tanto con su tempo, y un mal momento en la conexión ya no deja el show esperando a la laptop del DJ.
- Con dos canciones en los decks, ahora va primero la que **suena**, tanto para su copia (Spotify) como para su show, en Amadeus DMX y en Amadeus Link. Las canciones que ya salieron de los decks no hacen esperar a la que suena con las luces de su tempo, a veces por minutos en una computadora más lenta.
- **Amadeus Link** muestra todos los decks en su ventana: un título largo ya no oculta el deck de abajo.
- **djay Pro:** un track que ya estaba en un deck, sin haber sonado, cuando inicias Amadeus Link o el show se encuentra de inmediato; antes tenías que darle play o cargarlo otra vez. En una Mac esto necesita el permiso de Accesibilidad.
- **Windows:** la pantalla se queda encendida mientras corre un show.
- **Windows:** un show con **djay Pro** en la misma computadora vuelve a iniciar cuando Amadeus DMX está instalado para todos los usuarios: antes se detenía de inmediato con un error.
- **Windows:** al elegir **djay Pro** en la misma computadora, primero te dice lo que necesita: una suscripción Pro y su *salida OSC* (la versión gratuita de djay 6 no se puede seguir). Mientras el show espera, dice qué está haciendo djay y qué activar.
- Un show que se detiene por un error lo dice con palabras claras, y qué hacer después. Los detalles técnicos están en la página *Motor*.
- El icono gris de instrumentos en los decks avisa cuando **Instrument analysis** no está instalado: haz clic en él para instalarlo.
- **Windows:** los tracks con un nombre muy largo (una grabación en vivo que nombra a todos los intérpretes) tienen su propio show: antes se quedaban con las luces simples, sin copia o sin análisis.
- Cuando Amadeus no puede saber el género de una pista, dice *Género desconocido* y toca el show de siempre, en lugar de adivinar por el tempo (el hardstyle salía como psytrance o cinematic, el pop como house).
- **Genre recognition** es ahora una descarga pequeña aparte (unos 20 MB): escucha qué tipo de música suena, para que cada género tenga su propio show, también una canción de pop o rock en medio de un set de techno. La página del show la ofrece mientras no está instalada, y los paquetes opcionales ahora aparecen primero en Configuración › General.
- **Windows:** la instalación de *Instrument analysis* ya no falla en el último paso en algunas computadoras, con un error de certificado. Si una instalación falla, ahora dice por qué.
- Cuando el modelo de decisión de un set es OpenAI pero la computadora no tiene clave de API, el director basado en reglas ilumina los tracks y la página del show lo dice. Antes, la preparación de cada track terminaba en un error y su ícono de *IA* se quedaba trabajando.
- El título de un track en streaming que Amadeus ilumina con una copia ya no termina en un código.
- **Enviar comentarios** agrega los últimos errores del registro al reporte de un problema. Puedes verlos antes de enviarlo, y quitarlos.
- **Mixxx:** las luces siguen la música con un tiempo más parejo. Mixxx da su posición solo 15 veces por segundo, y por eso el reloj del show saltaba un poco hacia adelante y hacia atrás; ahora avanza parejo entre una y otra. En Amadeus DMX y en Amadeus Link.
- **Windows:** al iniciar un show con **Mixxx**, la app te avisa si todavía falta el puerto MIDI que necesita, con *Obtener loopMIDI* y la guía, y ya no hace falta abrir Mixxx una vez antes de que su mapeo *Amadeus DMX* quede en su lugar.
- En una computadora más lenta, el show propio de un track está listo mucho antes mientras corre un show: prepararlo ya no compite con las luces. El deck dice *Escribiendo el show* mientras tanto.
- Cuando el modelo de decisión de un set es OpenAI pero no hay clave de API, cada track se prepara una vez en lugar de dos.
- Los decks de un show que se detuvo ya no se quedan en pantalla, tampoco cuando después reproduces un archivo.
- El menú del director en la barra de herramientas sigue el modelo de decisión que eliges en *Configuración*, y ya no dice *Reglas* antes de saber el del set.
- **Windows:** el botón *Solo luces* junto al aviso sobre el escenario 3D ya no aparece cortado.

## 1.12.1

- The lights no longer go dark while the tempo glides in a mix of streamed tracks that aren't prepared yet: the light show that plays carries on until the new tempo settles.
- A club track is no longer lit as jazz, R&B or chill because the AI guessed wrong or its file has a wrong genre tag: when the music clearly plays like a club track, with a steady kick and no singing all the way through, the show follows the music. Sung songs keep their genre.
- Restarting the show no longer wipes its log: the logs of the last 20 runs are kept (in the data folder's `.cache/logs`), so after a problem at a gig you can still send it. The log now also holds the show's errors, and if the show ever hangs, where it got stuck.
- Powerful beam heads (a Sharpy, a 10R beam and the like) now play on your lights: they used to be kept dark whenever the DMX went to real lights, in *Perform + Visualise* and *Perform Only*, so most of the show stayed dark. They play the show you see in the visualiser.
- The **SHEHDS Beam 275W 10R** is in the fixture library (16 channels): its lamp is struck when the show starts.
- When a groove ends and the music calms down, the lights now calm down with it: they no longer go soft a bar or two while the beat is still going, or stay busy after it has stopped. Tracks are analysed again the first time they play after the update.
- Lights that can't change colour, like tungsten PAR cans on a dimmer, now take their turn when neighbouring lights alternate in colour (*Sequencing*, more often on *Boost*), instead of all staying on in white.
- **Mac:** On the playing track's picture in the decks card, hovering the step icons, the pause sign or the deck number shows what they mean again, instead of the track's title.
- Thanks to @Dj_Grantz and Richard for reporting these problems.

### Español

- Las luces ya no se apagan mientras el tempo cambia poco a poco en una mezcla de tracks en streaming que todavía no están preparados: el show de luces en curso continúa hasta que el nuevo tempo se estabiliza.
- Un track de club ya no se ilumina como jazz, R&B o chill porque la IA se equivocó o el archivo tiene una etiqueta de género incorrecta: cuando la música suena claramente como un track de club, con un bombo constante y sin canto de principio a fin, el show sigue a la música. Las canciones cantadas conservan su género.
- Reiniciar el show ya no borra su log: se guardan los logs de las últimas 20 ejecuciones (en `.cache/logs` de la carpeta de datos), así que después de un problema en un evento todavía puedes enviarlo. El log ahora también guarda los errores del show y, si alguna vez se congela, dónde se quedó atorado.
- Las cabezas móviles de beam potentes (una Sharpy, un beam 10R y similares) ahora se encienden: antes se quedaban apagadas cada vez que el DMX iba a luces reales, en *Luces + visualizar* y *Solo luces*, así que la mayor parte del show quedaba a oscuras. Ahora tocan el mismo show que ves en el visualizador.
- La **SHEHDS Beam 275W 10R** está en la biblioteca de fixtures (16 canales): su lámpara se enciende al empezar el show.
- Cuando un groove termina y la música se calma, las luces ahora se calman con ella: ya no se suavizan uno o dos compases antes mientras el ritmo sigue, ni siguen agitadas después de que se detuvo. Los tracks se vuelven a analizar la primera vez que suenan después de la actualización.
- Las luces que no pueden cambiar de color, como los PAR de tungsteno en un dimmer, ahora toman su turno cuando las luces vecinas alternan de color (*Secuencias*, más seguido en *Boost*), en vez de quedarse todas prendidas en blanco.
- **Mac:** En la imagen del track que suena en la tarjeta de decks, al pasar el puntero sobre los íconos de los pasos, la pausa o el número del deck se vuelve a ver qué significan, en vez del título del track.
- Gracias a @Dj_Grantz y a Richard por reportar estos problemas.

## 1.12.0

- **DJ Spot:** mark one or more lights on a rig as a DJ spot (*Lights the DJ* in the rig editor). They leave the show and light the DJ all night, through blackouts, strobes and between tracks, in a soft warm white: Amadeus works out how much light each gives from how strong it is, how far it is from the DJ and how bright the stage is. A moving head aims at the DJ and zooms to frame them.
- The track card shows the playing track on a picture of its genre, with the genre and the title in large type (three pictures for every genre). The picture takes on the colours the lights play and glows with them, in *Perform Only* too, where the card is larger. The preparation steps are small icons, explained when you hover; once a track is ready they fold into one *Ready* mark.
- **Afrobeats and amapiano** are genres of their own. Amapiano is recognised by its sound, even without a tag or an AI key: the lights play the log drum and the claps as two voices, in their own deep violet and amber (the other palettes in the breaks), with long smooth moves; a skipping kick no longer reads as a break. Afrobeats, recognised by its artist or its tag, rolls warm and laid back on the kick and the percussion. The show arc has an *Afro Night* event.
- In reggaeton's boom-tac the snare lights no longer blink back on for a moment with the next kick, and colours change on a hit, never while a light holds its note.
- **What's New and Feedback:** after an update a small window tells you what changed. Tell us what went wrong, or what you liked, with *Help › Send Feedback…*: the app sends it. To add screenshots or files, write a beta report on GitHub from the same window.
- **Night panel:** the night's controls have their own column beside the stage: stage, intensity, haze, your preferences and the show style always in view, the rest folded away. *Why* on the track card shows what the director decided for this part, every choice of it. With the show arc off, *Turn On* is right at the top.
- **Movement:** moving heads glide at a steady pace of their own while the lights play the rhythm, and go on the beat where the music asks for it, like the peak of a drop. Pick *Flowing* or *Beat* in the Night panel to keep one.
- **Ambience mode:** slow gobos, prisms and colour melts with no beat, for dinners, entrances and the room before the doors open. Its banner has a *Turn Off*.
- **Show Cam:** the visualiser cuts and dissolves between camera angles by itself, and *Clean Stage* hides everything but the stage for recording.
- **Test Bench:** try several lights side by side by hand, a hazer too; a light can follow another as its clone or its mirror. Trying values on a light no longer drops it to black in between.
- **DMX Output** has its own set picker, with *Save* and *Revert* in the page.
- **GigBARs and party bars** play as their separate lights: pars, derbies, strobes and lasers.
- **Linked fixtures:** one light can be in several sets. Change its name, address, mode or calibration in one set and the others follow, and it hangs in the same place on every rig they share. Duplicate a set as the same lights or as separate ones, *Combine* several sets into one, and *Lights Copied Between Sets* finds lights you copied by hand and links them.
- Right-click a set or a rig in its list for its menu: duplicate, rename, show in Finder or File Explorer, delete.
- Heads with an animation wheel or a second gobo wheel, like the MAC 700, lay a slowly moving texture over their gobo in Ambience mode, calm parts and build-ups.
- A laser hung high may lie flat over the crowd, and a laser aimed by hand keeps its pattern on its aim instead of fanning up to the ceiling. Timecode shows take a named show's colours.
- Reading a manual with AI (*Add Fixtures › From Manual*, *Import Manual* in the mapper) shows a spinner and the time so far.
- A track's title alone no longer overrules a genre clearly heard in its sound.
- **Mac:** big rigs, around a hundred lights with lasers, no longer crash the visualiser.
- Quitting or closing the window during a show asks first: the lights go dark the moment the show stops.
- Wall uplighters strike full in every phrase, and a light asked to shine strikes full: calm parts lower only the glow.
- Mirrored lights play alike again.
- Timecode shows of a song follow its verses and choruses, and *Feel* paces groove shows: a ballad no longer plays like a club drop.
- Hardstyle is counted at its own tempo, and a breath between vocal lines no longer pulls a section two bars early.
- djay: titles with accents and other letters are read right, and a tempo glide in a mix no longer stalls the show.
- Leaving *Perform Only* during a show no longer leaves the Night and Director panels saying no show is running.
- Nu-disco, disco house and French house, like Purple Disco Machine, get the disco show instead of house.
- VirtualDJ: a Spotify track lights up as soon as it's loaded, also on a DJ laptop through Amadeus Link. It used to stay dark for minutes, until VirtualDJ saved its library. Update the AmadeusLink plugin in VirtualDJ to get this.
- **Windows:** the brightness banner no longer shows at 100%, and Esc leaves Clean Stage.
- **Windows:** while a DJ plays, the *Start* button and the Test Bench's buttons no longer flicker.
- The sidebar wears the Amadeus DMX name on its side, quietly, in the free space under the pages. On a short window it steps aside.
- **Windows:** in a narrow window the toolbar shortens the track's name and shows the set, AI and mode menus as icons, instead of pushing its buttons out of view.
- **Windows:** side-by-side choices, like *Night* and *Director* above the Night panel, are one joined switch with halves of the same size.

### Español

- **Foco del DJ:** marca una o más luces de un rig como foco del DJ (*Ilumina al DJ* en el editor de rig). Salen del show e iluminan al DJ toda la noche, en apagones, estrobos y entre temas, con un blanco cálido y suave: Amadeus calcula cuánta luz da cada una según su potencia, su distancia al DJ y lo iluminado que está el escenario. Una cabeza móvil apunta al DJ y ajusta el zoom para encuadrarlo.
- La tarjeta del tema muestra el tema que suena sobre una imagen de su género, con el género y el título en grande (tres imágenes para cada género). La imagen toma los colores que tocan las luces y brilla con ellas, también en *Solo luces*, donde la tarjeta es más grande. Los pasos de preparación son íconos pequeños que se explican al pasar el cursor; cuando un tema está listo se pliegan en una sola marca *Listo*.
- **Afrobeats y amapiano** son géneros propios. El amapiano se reconoce por su sonido, incluso sin etiqueta ni clave de IA: las luces tocan el log drum y las palmas como dos voces, en su propio violeta profundo y ámbar (las otras paletas en los breaks), con movimientos largos y suaves; un bombo que salta ya no se lee como un break. El afrobeats, reconocido por su artista o su etiqueta, rueda cálido y relajado sobre el bombo y la percusión. El arco del show tiene el evento *Afro Night*.
- En el boom-tac del reguetón, las luces de la caja ya no se vuelven a encender un instante con el siguiente bombo, y los colores cambian con un golpe, nunca mientras una luz sostiene su nota.
- **Novedades y comentarios:** después de una actualización, una ventanita te cuenta qué cambió. Cuéntanos qué falló, o qué te gustó, con *Ayuda › Enviar comentarios…*: la app lo envía. Para añadir capturas o archivos, escribe un informe beta en GitHub desde la misma ventana.
- **Panel de la noche:** los controles de la noche tienen su propia columna junto al escenario: etapa, intensidad, haze, tus preferencias y el estilo del show siempre a la vista, el resto plegado. *Por qué* en la tarjeta del tema muestra qué decidió el director para esta parte, cada una de sus decisiones. Con el arco del show apagado, *Activar* está arriba del todo.
- **Movimiento:** los cabezales se deslizan a un ritmo propio y constante mientras las luces marcan el ritmo, y van al compás donde la música lo pide, como el pico de un drop. Elige *Fluido* o *Al ritmo* en el panel de la noche para quedarte con uno.
- **Modo Ambiente:** gobos lentos, prismas y colores que se funden sin ritmo, para cenas, entradas y la sala antes de abrir. Su aviso tiene *Apagar*.
- **Show Cam:** el visualizador corta y funde entre ángulos de cámara por sí solo, y *Escenario limpio* oculta todo menos el escenario para grabar.
- **Banco de pruebas:** prueba varias luces lado a lado a mano, también una máquina de haze; una luz puede seguir a otra como su clon o su espejo. Probar valores en una luz ya no la deja a oscuras entre uno y otro.
- **Salida DMX** tiene su propio selector de set, con *Guardar* y *Revertir* en la página.
- **GigBARs y barras de fiesta** tocan como sus luces por separado: pares, derbys, estrobos y láseres.
- **Fixtures vinculados:** una luz puede estar en varios sets. Cambia su nombre, dirección, modo o calibración en un set y los demás la siguen, y cuelga en el mismo lugar en cada rig que comparten. Duplica un set como las mismas luces o como luces separadas, *Combinar* une varios sets en uno, y *Luces copiadas entre sets* encuentra las luces que copiaste a mano y las vincula.
- Haz clic derecho en un set o un rig de su lista para ver su menú: duplicar, renombrar, mostrar en el Finder o el Explorador de archivos, eliminar.
- Los cabezales con rueda de animación o una segunda rueda de gobos, como el MAC 700, ponen una textura que se mueve despacio sobre su gobo en el modo Ambiente, las partes tranquilas y las subidas.
- Un láser colgado alto puede quedar plano sobre el público, y un láser apuntado a mano mantiene su figura en su punto en vez de abrirse hasta el techo. Los shows de timecode toman los colores de un show con nombre.
- Leer un manual con IA (*Agregar fixtures › Desde el manual*, *Importar manual* en el mapeador) muestra un indicador de progreso y el tiempo transcurrido.
- El título de un tema por sí solo ya no se impone a un género que se oye claramente en su sonido.
- **Mac:** los rigs grandes, de unas cien luces con láseres, ya no hacen fallar el visualizador.
- Salir o cerrar la ventana durante un show pregunta primero: las luces se apagan en cuanto el show se detiene.
- Los uplights de pared golpean a fondo en cada frase, y una luz que debe brillar golpea a fondo: las partes tranquilas solo bajan el brillo de fondo.
- Las luces en espejo vuelven a tocar igual.
- Los shows de timecode de una canción siguen sus estrofas y coros, y *Sensación* marca el ritmo de los shows de groove: una balada ya no suena como un drop de club.
- El hardstyle se cuenta a su propio tempo, y una respiración entre líneas de voz ya no adelanta una sección dos compases.
- djay: los títulos con acentos y otras letras se leen bien, y un cambio de tempo en una mezcla ya no detiene el show.
- Al salir de *Solo luces* durante un show, los paneles de la noche y del director ya no dicen que no hay ningún show en curso.
- VirtualDJ: una pista de Spotify se ilumina en cuanto se carga, también en la laptop de un DJ con Amadeus Link. Antes se quedaba oscura varios minutos, hasta que VirtualDJ guardaba su biblioteca. Actualiza el plugin AmadeusLink en VirtualDJ para tenerlo.
- **Windows:** el aviso de brillo ya no aparece al 100 %, y Esc sale de Escenario limpio.
- **Windows:** mientras un DJ toca, el botón *Iniciar* y los botones del Banco de pruebas ya no parpadean.
- El nu-disco, el disco house y el French house, como Purple Disco Machine, reciben el show de disco en vez del de house.
- **Windows:** en una ventana estrecha, la barra de herramientas acorta el nombre del tema y muestra los menús de set, IA y modo como íconos, en vez de sacar sus botones de la vista.
- **Windows:** las opciones lado a lado, como *Noche* y *Director* sobre el panel de la noche, son un solo selector unido con mitades del mismo tamaño.
- La barra lateral lleva el nombre Amadeus DMX de lado, discreto, en el espacio libre bajo las páginas. En una ventana baja se aparta.
