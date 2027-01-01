# How it works

This page explains how TunesBack calculates the results of a recap.

- [Sources and periods](#sources-and-periods)
- [Combining sources](#combining-sources)
- [Matching songs](#matching-songs)
- [New finds](#new-finds)
- [Listening age](#listening-age)

## Sources and periods

The **Library** page and the calendar button show the data of each source on one timeline, together with the selected period. The recap uses the sources that you tick, and sources that you connect later are included until you remove the tick.

The available period depends on the source. An account or the log of a player contains each listen from its first day. An iTunes or foobar2000 library contains only its readings, and a Spotify download ends on the day of the request. If a selected source does not cover the whole period, TunesBack indicates this gap before the recap is created and suggests the dates that your sources do cover. A dot on the calendar button indicates that the current recap contains such a gap.

A library is counted between the two readings that are closest to the beginning and the end of the period. If this range includes time outside the period, the corresponding part of the line appears in yellow. If most of the time between the readings lies outside the period, the library is excluded from the recap.

## Combining sources

Plays from different apps are added together, and a play that several apps recorded is counted once.

- **Sources that record every listen** (Last.fm, ListenBrainz, Spotify, Plex and the log of a Rockbox player) are compared play by play. The same song at the same time represents one listen. As a result, Spotify plays that are also scrobbled to Last.fm are not counted twice.
- **Play counts** (iTunes and foobar2000) contain no dates. If such a library is combined with Last.fm or ListenBrainz, TunesBack asks whether the app sends its plays to this service. If this is the case, each song is counted once, based on the source with the higher number of plays. Otherwise, the plays are added together.
- **Two versions of the same library**, such as two exports or a library that was transferred to another app with its play counts, are counted once.

## Matching songs

Songs are matched across sources by title and main artist. The comparison ignores differences in case and accents, as well as the following variations between services:

- curly and straight quotation marks
- the label "[Explicit]"
- featured artists in the title or in the artist name, such as "Song (feat. X)" and "Artist feat. X"
- "&", "and" and "," between names, such as "A & B" and "A, B"

Remasters, live versions, remixes and edits are regarded as different songs. The rankings display all names in the spelling of the source, and duos such as "Simon & Garfunkel" are treated as one artist.

Sources that record every listen obtain genre, release year, length and artwork from your iTunes library, provided that the library contains the song. Genres and the listening age are consequently also available for these sources. Artwork originates from the music file where possible, and otherwise from the service. Last.fm does not record the length of a song. For songs outside your library, the listening time is therefore based on an average length and is marked as an estimate.

## New finds

- **Last.fm, ListenBrainz, Plex and Spotify:** A new find is a song whose first play occurred within the period. **Discoveries** apply the same principle to artists and require at least one month of history before the period.
- **iTunes, foobar2000 and the Rockbox database:** A new find is a song that was added to the library and played within the period.

Between readings, TunesBack identifies songs by the **Persistent ID** of iTunes, which remains unchanged when a file is renamed, moved or tagged again. If the identifiers have changed, for example in a rebuilt library, TunesBack compares title, artist and album where the result is unambiguous, and then applies the [matching between sources](#matching-songs). A track that was added before the period according to the library and that cannot be matched is excluded from the period, since its entire history would otherwise be counted.

## Listening age

The listening age is based on every play in all of your sources, regardless of the period of the recap. Each additional source therefore improves the result.

1. The plays of all songs are added together by release year.
2. Among all ranges of five consecutive years, the range with the most plays represents your era.
3. Under the assumption that you were 18 years old in the middle of this era, the listening age is the **current year − (middle of the era − 18)**.

For example, the era from 2010 to 2014 has its middle in 2012. A person who was 18 years old at that time was born in 1994, and the listening age in 2025 is therefore 31. A listening age below your real age indicates a preference for newer music, whereas a higher value indicates a preference for older music.

The calculation is implemented in [`tunesback/stats/listening_age.py`](../tunesback/stats/listening_age.py). The result appears on its own page, and you decide whether the Overview and the Wrapped cards include the listening age.
