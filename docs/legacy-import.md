# Importing the old daily magnet files

Before version 1.7.0, BIND kept its archive in daily text files named `magnets_YYYY-MM-DD.txt`, one magnet link per line. The import command copies them into the SQLite archive (`bind.db`). It only adds records, never changes or removes the files, and can be run again: a hash that is already in the archive is left as it is.

## Running it

Back up `bind.db` first. Put the old files in a folder inside the data folder (for example `/app/data/magnets`), then run the import as the owner of the data folder, so the archive files keep the owner the app needs:

```sh
docker exec --user PUID:PGID bind python -m src.core.migrate \
    --magnets-dir /app/data/magnets --db-path /app/data/bind.db
```

Replace `PUID:PGID` with the IDs the container runs with (the `PUID` and `PGID` you set, or the owner shown by `docker exec bind stat -c %u:%g /app/data`).

The command logs counts and file names with line numbers, never titles. It exits with:

| Code | Meaning |
| --- | --- |
| 0 | Every line of every daily file was imported (or was already in the archive). |
| 1 | The import stopped and nothing was saved (for example an unreadable file). Fix the cause and run it again. |
| 2 | The options were not understood. Nothing was done. |
| 3 | Incomplete: the rest was imported, but some lines or files were skipped or held back and need review. The log says what. |

The verified count in the log is the number of different hashes from the accepted lines that are now in the archive, including ones that were there before. It is not the number of new records.

Keep the original files until you have checked the archive.

## How titles are read

Two versions wrote these files, in the same shape: `magnet:?xt=urn:btih:HASH&dn=TITLE`, then `&tr=TRACKER` for each tracker.

- **v1.0** wrote the title exactly as it was, spaces, `&`, `+` and `%` included.
- **v1.1.0 and later** encoded it: a space became `+`, other special characters became `%XX`.

So `Pride & Prejudice` appears as `Pride & Prejudice` in a v1.0 file and as `Pride+%26+Prejudice` in a later one. The import reads each title like this:

- A title with a character the encoder never writes (a space, `&`, a comma, an accented letter and so on) can only come from v1.0. It is kept as written: `C++ Fundamentals` stays `C++ Fundamentals`.
- A title without `+` or `%` reads the same either way.
- Any other title, such as `Great+Audiobook`, could be either: the v1.0 title `Great+Audiobook` or the encoded `Great Audiobook`. A single line containing `C++` is also ambiguous. Even an entire file of such lines cannot tell us which writer produced it.

Ambiguous titles are held back by default. The log lists the first 20 by file and line (`Held back 2 ambiguous titles (file:line magnets_2026-01-09.txt:2, …)`) and the command exits with 3. Look at those lines in the original files and choose:

| Option | Effect on ambiguous titles |
| --- | --- |
| `--ambiguous-titles hold` | Leave them out and list them (the default). |
| `--ambiguous-titles decode` | Read `+` as a space and `%XX` as the character it encodes, as v1.1.0 and later meant it. |
| `--ambiguous-titles literal` | Keep them exactly as written, as v1.0 meant it. |

Run the same command again with the option added. For a mixed archive, group copies of the lines by interpretation in separate folders with the original filenames, then import each group with its matching option. Records already imported are not changed, so only the held titles are added. The option applies to every ambiguous title in that run; a title imported with one reading is not changed by a later run with the other.

## Files and lines with damaged data

If another file already supplied a hash, importing a repaired copy leaves its stored date and title unchanged. Check those fields separately when the same hash appears on several days.

- **Impossible date in the file name.** A file named like a daily file but for a day that does not exist (such as `magnets_2026-02-31.txt`) is skipped as a whole, counted and reported.
- **Damaged text.** A line that is not valid UTF-8 is skipped, counted and reported by file and line. The importer never substitutes damaged bytes with a replacement character. A genuine UTF-8 replacement character is preserved, as are valid lines around damaged ones.

The log lists the first 20 locations in each category and counts every occurrence. Either case makes the command exit with 3. The original files are never changed. To import the skipped data, work on a copy: give it the correct date or repair the line, put it in a separate folder and run the import on that folder. Running the import again on the same files gives the same report and changes nothing that is already in the archive.

## Lines that are skipped

A line is skipped, counted and reported when it is not a magnet link in the shape above, its title is empty, or its hash is not exactly 40 hexadecimal digits. A hash that is one digit too long is never shortened, so it cannot take the place of a valid record with the same first 40 digits.

Titles cannot be told apart from trackers when a v1.0 title itself contains the text `&tr=`: the title ends there. Check such titles by hand if you know of any.
