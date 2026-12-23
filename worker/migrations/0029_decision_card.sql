-- A question card an agent put on its issue at the source (a Paperclip issue's pending cards; loopboard#5), kept with
-- the decision made from it: JSON `{id, kind, url, link_only, buttons}`, where `buttons` are the card's own choices as
-- `{id, label}`. Reads link to `url`; sending an answer back to the card (loopboard#73) needs the id, kind and buttons.
-- Null for every decision that is not a card. Expand-only: one nullable column that code without it never touches.
alter table decisions add column card text;
