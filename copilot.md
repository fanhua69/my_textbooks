# Textbook shell functions

These functions are defined in
`~/Library/Mobile Documents/com~apple~CloudDocs/fanhua/zsh/functions/textbook.sh`.
They use `TEXTBOOKPATH` as the textbook repository root.

```sh
wb() {
  "${TEXTBOOKPATH}/scripts/write_book.py" "$@"
}

cc () {
  "${TEXTBOOKPATH}/scripts/check_chapter_links.py" "$@"
}

cf() {
  "${TEXTBOOKPATH}/scripts/check_folder_names.py" "$@" && "cc"
}

ic() {
  "${TEXTBOOKPATH}/scripts/insert_chapter.py" "$@" && "cf"
}

sc() {
  "${TEXTBOOKPATH}/scripts/split_chapter.py" "$@" && "cf"
}

mc() {
  "${TEXTBOOKPATH}/scripts/move_chapters.py" "$@" && "cf"
}

ac() {
  "${TEXTBOOKPATH}/scripts/add_chapter.py" "$@" && "cf"
}

dc() {
  "${TEXTBOOKPATH}/scripts/delete_chapter.py" "$@" && "cf"
}

# 把只有一个 index.md的目录，换成一个md文件：
f2f() {
  "${TEXTBOOKPATH}/scripts/change_folder_to_file.py" "$@" && "cf"
}

# 把index.md改名 _index.md:
rn () {
  "${TEXTBOOKPATH}/scripts/rename_index_contents.py" "$@" && "cf"
}

# 把md文件里的tab换成 | , 加 -｜-｜-，变成一个markdown table:
ct () {
  "${TEXTBOOKPATH}/scripts/convert_to_table.py.py" "$@" && "cf"
}
```

`cf` runs the folder-name checker and then `cc` to rebuild Markdown navigation.
The editing helpers, including `dc`, run their corresponding script and then
`cf`. `dc` accepts a single section or a same-parent inclusive range, such as
`10.13.13-10.13.15`.

When rebuilding Markdown, convert underscores in display titles to spaces.
Preserve underscores in filenames and links.
