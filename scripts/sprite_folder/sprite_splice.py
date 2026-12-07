"""Cut a sprite sheet into sprites/<index>.png.

The index is absolute: row * num_columns + col, so starting at a later row never overwrites earlier sprites.

Usage (from scripts/sprite_folder/):
    python sprite_splice.py                                  # every row of the sheet
    python sprite_splice.py --start-row 107                  # only rows 107 and below (sprites 1284+)
    python sprite_splice.py --start-row 100 --end-row 102    # rows 100-101 only
    python sprite_splice.py --sheet pokemonicons-sheet.png   # use a different sheet
"""
import argparse
import os

from PIL import Image

DEFAULT_SHEET = "pokemonicons-sheet-20261129.png"
SPRITE_WIDTH = 40
SPRITE_HEIGHT = 30
NUM_COLUMNS = 12


def save_sprites(sprite_sheet, start_row, end_row):
    os.makedirs("sprites", exist_ok=True)
    for row in range(start_row, end_row):
        for col in range(NUM_COLUMNS):
            left = col * SPRITE_WIDTH
            top = row * SPRITE_HEIGHT
            sprite = sprite_sheet.crop((left, top, left + SPRITE_WIDTH, top + SPRITE_HEIGHT))
            sprite.save(f"sprites/{row * NUM_COLUMNS + col}.png")


def find_forms(start, end):
    for i in range(start, end):
        active = Image.open(f"sprites/{i}.png")
        active.show()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sheet", default=DEFAULT_SHEET, help=f"sprite sheet image (default {DEFAULT_SHEET})")
    parser.add_argument("--start-row", type=int, default=0, help="first row to cut (default 0)")
    parser.add_argument("--end-row", type=int, default=None, help="row to stop before (default: last row of the sheet)")
    args = parser.parse_args()

    sprite_sheet = Image.open(args.sheet)
    sheet_rows = sprite_sheet.height // SPRITE_HEIGHT
    end_row = sheet_rows if args.end_row is None else args.end_row

    if not 0 <= args.start_row < end_row <= sheet_rows:
        parser.error(f"need 0 <= start-row < end-row <= {sheet_rows} (sheet has {sheet_rows} rows)")

    first, last = args.start_row * NUM_COLUMNS, end_row * NUM_COLUMNS - 1
    print(f"{args.sheet}: saving rows {args.start_row}-{end_row - 1} (sprites {first}-{last})")
    save_sprites(sprite_sheet, args.start_row, end_row)


if __name__ == "__main__":
    main()
    # find_forms(1100, 1110)
