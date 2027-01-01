"""docs/contract.schema.json, written by `python -m contract_kit.tables --write`. Do not edit."""
import json

SCHEMA = json.loads(r"""{
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "$id": "contract.schema.json",
 "title": "Loopboard connector contract, version 1",
 "description": "docs/contract.md in a form a program can check. One message is `#/$defs/message`; the other parts are named in the document. Unknown fields are allowed everywhere.",
 "$ref": "#/$defs/message",
 "$defs": {
  "time": {
   "type": "string",
   "maxLength": 40,
   "pattern": "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$",
   "description": "time with an offset, such as `2026-12-26T09:30:00Z`"
  },
  "address": {
   "type": "string",
   "maxLength": 500,
   "pattern": "^[a-z][a-z0-9+.-]*:\\S+$",
   "description": "address: a web address, or `<word>:<id>` for something with no page"
  },
  "who": {
   "type": "string",
   "pattern": "^(agent|human|source):[A-Za-z0-9._-]{1,64}$",
   "description": "`agent:<name>`, `human:<name>` or `source:<name>`"
  },
  "record_id": {
   "type": "string",
   "minLength": 1,
   "maxLength": 200,
   "description": "record id"
  },
  "fingerprint": {
   "type": "string",
   "minLength": 1,
   "maxLength": 64,
   "description": "fingerprint"
  },
  "version": {
   "type": "integer",
   "minimum": 0,
   "maximum": 9007199254740991,
   "description": "whole number"
  },
  "page": {
   "type": "string",
   "maxLength": 500,
   "pattern": "^(?!/)(?!(.*/)?\\.\\.(/|$)).*\\.md$",
   "description": "path of a page in the owner's notes: relative, ends in `.md`, no `..`"
  },
  "envelope": {
   "type": "object",
   "properties": {
    "contract": {
     "const": 1,
     "description": "the version of this format"
    },
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 64,
     "description": "this message's own id. The same one when the same message is sent again, a new one for everything else"
    },
    "type": {
     "enum": [
      "record.changed",
      "record.gone",
      "listing",
      "run.report"
     ],
     "description": "what the message says"
    }
   },
   "required": [
    "contract",
    "id",
    "type"
   ]
  },
  "message": {
   "description": "One message. `type` says which part it carries.",
   "allOf": [
    {
     "$ref": "#/$defs/envelope"
    },
    {
     "if": {
      "properties": {
       "type": {
        "const": "record.changed"
       }
      },
      "required": [
       "type"
      ]
     },
     "then": {
      "properties": {
       "record": {
        "$ref": "#/$defs/record"
       }
      },
      "required": [
       "record"
      ]
     }
    },
    {
     "if": {
      "properties": {
       "type": {
        "const": "record.gone"
       }
      },
      "required": [
       "type"
      ]
     },
     "then": {
      "properties": {
       "record": {
        "$ref": "#/$defs/gone"
       }
      },
      "required": [
       "record"
      ]
     }
    },
    {
     "if": {
      "properties": {
       "type": {
        "const": "listing"
       }
      },
      "required": [
       "type"
      ]
     },
     "then": {
      "properties": {
       "listing": {
        "$ref": "#/$defs/listing"
       }
      },
      "required": [
       "listing"
      ]
     }
    },
    {
     "if": {
      "properties": {
       "type": {
        "const": "run.report"
       }
      },
      "required": [
       "type"
      ]
     },
     "then": {
      "properties": {
       "run": {
        "$ref": "#/$defs/run"
       }
      },
      "required": [
       "run"
      ]
     }
    }
   ]
  },
  "request": {
   "type": "object",
   "properties": {
    "messages": {
     "type": "array",
     "minItems": 1,
     "maxItems": 100,
     "description": "1 to 100 messages, in the order they happened"
    }
   },
   "required": [
    "messages"
   ]
  },
  "record": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the source's own id for it. It never changes and is never used for something else"
    },
    "version": {
     "$ref": "#/$defs/version",
     "description": "rises when the record changes; see [Versions](#versions-and-ties)"
    },
    "fingerprint": {
     "$ref": "#/$defs/fingerprint",
     "description": "short code worked out from the content; see [Fingerprints](#fingerprints)"
    },
    "kind": {
     "enum": [
      "work",
      "run",
      "change",
      "request",
      "question",
      "follow_up",
      "context"
     ],
     "description": "what it is; see [Kinds](#kinds)"
    },
    "title": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "one line"
    },
    "state": {
     "enum": [
      "backlog",
      "todo",
      "in_progress",
      "blocked",
      "review",
      "done",
      "canceled"
     ],
     "description": "where it stands. The first five are open. Needed for every kind but `context`"
    },
    "waits_on": {
     "$ref": "#/$defs/who",
     "description": "who has the next step. Needed while the record is open; see [Who it waits on](#who-it-waits-on)"
    },
    "url": {
     "type": "string",
     "maxLength": 500,
     "pattern": "^https?://\\S+$",
     "description": "page a person opens. Without it, the first web address in `addresses`"
    },
    "shown_as": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the id people know it by, when that is not `id`, such as `helper#142`. It may change; `id` never does"
    },
    "addresses": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/address"
     },
     "maxItems": 20,
     "description": "names this record answers to, so others can link to it; see [Links](#links-by-address)"
    },
    "links": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/link"
     },
     "maxItems": 100,
     "description": "what it has to do with other records"
    },
    "project": {
     "type": "string",
     "pattern": "^[A-Z][A-Z0-9]{1,9}$",
     "description": "the board's project key. Needed for kind `context`"
    },
    "epic": {
     "type": "string",
     "pattern": "^[A-Z][A-Z0-9]{1,9}-E[0-9]+$",
     "description": "key of the epic it belongs to"
    },
    "task": {
     "type": "string",
     "pattern": "^[A-Z][A-Z0-9]{1,9}-[0-9]+$",
     "description": "key of the task it belongs to"
    },
    "refs": {
     "type": "array",
     "items": {
      "type": "string",
      "pattern": "^[A-Z][A-Z0-9]{1,9}-[0-9]+$"
     },
     "maxItems": 10,
     "description": "other names people use for it in titles, such as `OPS-1`"
    },
    "own_task": {
     "type": "boolean",
     "description": "`true`: make a task for it when it belongs to none. Default `false`"
    },
    "catch_all": {
     "type": "boolean",
     "description": "`true` on one record of the source: a `follow_up` that is about nothing known goes to this record's task"
    },
    "source_state": {
     "type": "string",
     "minLength": 1,
     "maxLength": 100,
     "description": "the state in the source's own words"
    },
    "owner": {
     "$ref": "#/$defs/who",
     "description": "who is responsible for it, whoever has the next step"
    },
    "blocked_reason": {
     "enum": [
      "needs_input",
      "other"
     ],
     "description": "why it is `blocked`. `needs_input`: someone has to answer something"
    },
    "next_step": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the next step, one line"
    },
    "last_activity_at": {
     "$ref": "#/$defs/time",
     "description": "when work on it last moved. Without it, when the gateway got this version"
    },
    "text": {
     "type": "string",
     "minLength": 1,
     "maxLength": 16000,
     "description": "the full description, Markdown allowed. A task's goal and description are read from it"
    },
    "done_when": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "what must be true when it is finished"
    },
    "labels": {
     "type": "array",
     "items": {
      "type": "string",
      "minLength": 1,
      "maxLength": 50
     },
     "maxItems": 20,
     "description": "the source's labels"
    },
    "progress": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/progress"
     },
     "maxItems": 10,
     "description": "newest lines someone wrote on it. The board also keeps the ones it got before"
    },
    "sign_of_life": {
     "$ref": "#/$defs/sign_of_life",
     "description": "last time an agent was seen working on it"
    },
    "wait": {
     "$ref": "#/$defs/wait",
     "description": "a planned wait. `{}` means it waits and nothing is booked"
    },
    "answers": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/given_answer"
     },
     "maxItems": 20,
     "description": "answers the owner gave here to questions of any source"
    },
    "asked_here": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/asked_here"
     },
     "maxItems": 10,
     "description": "questions an agent asked here without naming their code; see [asked_here](#asked_here)"
    },
    "change": {
     "$ref": "#/$defs/change",
     "description": "only for kind `change`"
    },
    "question": {
     "$ref": "#/$defs/question",
     "description": "needed for kind `question`, and only used there"
    },
    "context": {
     "$ref": "#/$defs/context",
     "description": "needed for kind `context`, and only used there"
    },
    "not_read": {
     "type": "array",
     "items": {
      "enum": [
       "url",
       "addresses",
       "links",
       "project",
       "epic",
       "task",
       "refs",
       "source_state",
       "owner",
       "blocked_reason",
       "next_step",
       "last_activity_at",
       "text",
       "done_when",
       "labels",
       "progress",
       "sign_of_life",
       "wait",
       "answers",
       "asked_here",
       "change"
      ]
     },
     "maxItems": 20,
     "description": "names of fields this run could not read. The board keeps what it had for them"
    }
   },
   "required": [
    "id",
    "version",
    "fingerprint",
    "kind",
    "title"
   ],
   "allOf": [
    {
     "if": {
      "properties": {
       "kind": {
        "const": "context"
       }
      },
      "required": [
       "kind"
      ]
     },
     "then": {
      "required": [
       "context",
       "project"
      ]
     },
     "else": {
      "required": [
       "state"
      ]
     }
    },
    {
     "if": {
      "properties": {
       "kind": {
        "const": "question"
       }
      },
      "required": [
       "kind"
      ]
     },
     "then": {
      "required": [
       "question"
      ]
     }
    },
    {
     "if": {
      "properties": {
       "kind": {
        "not": {
         "const": "context"
        }
       },
       "state": {
        "enum": [
         "backlog",
         "todo",
         "in_progress",
         "blocked",
         "review"
        ]
       }
      },
      "required": [
       "kind",
       "state"
      ]
     },
     "then": {
      "required": [
       "waits_on"
      ]
     }
    }
   ],
   "description": "The record's full current state."
  },
  "link": {
   "type": "object",
   "properties": {
    "type": {
     "type": "string",
     "maxLength": 40,
     "pattern": "^[a-z_]+$",
     "examples": [
      "delivered_by",
      "delivers",
      "closes",
      "worked_by",
      "requested_by",
      "about",
      "asks"
     ],
     "description": "see the table below"
    },
    "to": {
     "$ref": "#/$defs/address",
     "description": "an address of the other record"
    },
    "in": {
     "$ref": "#/$defs/address",
     "description": "only with `asks`: the place where the question was seen. The link counts only when the question's `asked_in` is that place"
    }
   },
   "required": [
    "type",
    "to"
   ]
  },
  "progress": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 80,
     "description": "the source's own id for the line, unique within the record. A line already known is not stored again"
    },
    "at": {
     "$ref": "#/$defs/time",
     "description": "when it was written"
    },
    "by": {
     "type": "string",
     "minLength": 1,
     "maxLength": 64,
     "description": "who wrote it. The owner's own lines are `human:<name>`"
    },
    "kind": {
     "enum": [
      "comment",
      "report",
      "result",
      "blocked"
     ],
     "description": "what sort of line it is"
    },
    "text": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "plain text, one line"
    }
   },
   "required": [
    "id",
    "at",
    "by",
    "kind",
    "text"
   ]
  },
  "sign_of_life": {
   "type": "object",
   "properties": {
    "at": {
     "$ref": "#/$defs/time",
     "description": "when the agent was last seen working"
    },
    "note": {
     "type": "string",
     "minLength": 1,
     "maxLength": 120,
     "description": "what it was doing, one line"
    },
    "idle": {
     "type": "boolean",
     "description": "`true`: the agent ended its turn and waits for input"
    }
   },
   "required": [
    "at"
   ]
  },
  "wait": {
   "type": "object",
   "properties": {
    "until": {
     "$ref": "#/$defs/time",
     "description": "when it wakes by itself"
    },
    "event": {
     "type": "string",
     "minLength": 1,
     "maxLength": 80,
     "description": "what can wake it sooner, one short phrase"
    }
   }
  },
  "given_answer": {
   "type": "object",
   "properties": {
    "to": {
     "$ref": "#/$defs/address",
     "description": "address of the question, such as `code:D-12`"
    },
    "text": {
     "type": "string",
     "minLength": 1,
     "maxLength": 2000,
     "description": "the answer in the owner's words"
    },
    "at": {
     "$ref": "#/$defs/time",
     "description": "when it was given"
    },
    "by": {
     "type": "string",
     "maxLength": 80,
     "pattern": "^human:\\S.*$",
     "description": "`human:<name>`"
    },
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 80,
     "description": "the source's own id for the answer"
    }
   },
   "required": [
    "to",
    "text",
    "at",
    "by",
    "id"
   ]
  },
  "asked_here": {
   "type": "object",
   "properties": {
    "address": {
     "$ref": "#/$defs/address",
     "description": "an address of its own, such as `ask:142-7`. An answer in `answers` names it in `to`"
    },
    "in": {
     "$ref": "#/$defs/address",
     "description": "the place where it was asked, as in the `asked_in.address` of the question with the code"
    },
    "at": {
     "$ref": "#/$defs/time",
     "description": "when it was asked"
    },
    "options": {
     "type": "array",
     "items": {
      "type": "string",
      "minLength": 1,
      "maxLength": 300
     },
     "maxItems": 10,
     "description": "the words of its choices"
    },
    "open": {
     "type": "boolean",
     "description": "`true`: the record waits for the answer to it now"
    }
   },
   "required": [
    "address",
    "in",
    "at"
   ]
  },
  "change": {
   "type": "object",
   "properties": {
    "merged_at": {
     "$ref": "#/$defs/time",
     "description": "when it was merged"
    },
    "live_at": {
     "$ref": "#/$defs/time",
     "description": "when it went live"
    },
    "scope": {
     "enum": [
      "docs",
      "tests",
      "docs_tests",
      "code"
     ],
     "description": "what it touches. Anything but `code` has nothing to release"
    },
    "branch": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the branch it comes from"
    }
   }
  },
  "choice": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the source's id for the choice, such as `a`"
    },
    "label": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "the words on it"
    },
    "note": {
     "type": "string",
     "minLength": 1,
     "maxLength": 500,
     "description": "what it means"
    }
   },
   "required": [
    "id",
    "label"
   ]
  },
  "question": {
   "type": "object",
   "properties": {
    "text": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "the question, one line"
    },
    "code": {
     "type": "string",
     "minLength": 1,
     "maxLength": 40,
     "pattern": "^\\S+$",
     "description": "short code people answer with, such as `D-12`. The question then also answers to the address `code:D-12`"
    },
    "status": {
     "enum": [
      "open",
      "answered",
      "done",
      "failed",
      "moot",
      "expired",
      "dropped"
     ],
     "description": "`answered`: an answer was given. `done` and `failed`: what came of acting on it. `moot`, `expired`, `dropped`: over without an answer"
    },
    "how_to_answer": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "one line that says where or how to answer"
    },
    "options": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/choice"
     },
     "maxItems": 40,
     "description": "the choices"
    },
    "pick": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "id of the choice the asker recommends"
    },
    "details": {
     "type": "string",
     "minLength": 1,
     "maxLength": 1000,
     "description": "why it is asked and what the choices mean. Markdown allowed"
    },
    "details_from": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "where the details come from, one line"
    },
    "details_drafted": {
     "type": "boolean",
     "description": "`true`: the details were written afterwards, not by the asker"
    },
    "optional": {
     "type": "boolean",
     "description": "`true`: nothing waits for the answer. The board shows it under Later and does not count it. Left out: the owner is needed"
    },
    "asked_at": {
     "$ref": "#/$defs/time",
     "description": "when it was asked"
    },
    "asked_in": {
     "$ref": "#/$defs/asked_in",
     "description": "where it was asked"
    },
    "answer": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "the answer in words"
    },
    "answered_by": {
     "type": "string",
     "maxLength": 100,
     "pattern": "^(human|agent)(:.+)?$",
     "description": "`human:<name>`, `agent:<name>`, or just `human` or `agent`"
    },
    "answered_at": {
     "$ref": "#/$defs/time",
     "description": "when it was answered"
    },
    "answered_via": {
     "enum": [
      "board",
      "chat",
      "source"
     ],
     "description": "where the answer was given"
    },
    "closed_at": {
     "$ref": "#/$defs/time",
     "description": "when it was over"
    },
    "outcome": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "what shows that the answer was acted on, one line"
    },
    "form": {
     "$ref": "#/$defs/form",
     "description": "how the board may ask it by itself, if you also declared `answer`. Without it the board shows the choices and its `url`"
    }
   },
   "required": [
    "text",
    "status"
   ]
  },
  "asked_in": {
   "type": "object",
   "properties": {
    "kind": {
     "enum": [
      "chat",
      "run",
      "topic",
      "job"
     ],
     "description": "what sort of place"
    },
    "name": {
     "type": "string",
     "minLength": 1,
     "maxLength": 120,
     "description": "its name, as a person knows it"
    },
    "address": {
     "$ref": "#/$defs/address",
     "description": "its address. A record that has the same address is where the question belongs"
    }
   },
   "required": [
    "kind"
   ]
  },
  "form": {
   "type": "object",
   "properties": {
    "version": {
     "type": "string",
     "minLength": 1,
     "maxLength": 64,
     "description": "code worked out from everything the form asks. It comes back with the answer, so you can tell whether the question has changed"
    },
    "type": {
     "enum": [
      "confirm",
      "questions"
     ],
     "description": "`confirm`: accept or reject; the question's `options` must hold the two ids `accept` and `reject`. `questions`: one or more questions"
    },
    "reason": {
     "enum": [
      "no",
      "optional",
      "required"
     ],
     "description": "`confirm`: whether a reject takes a reason"
    },
    "reason_label": {
     "type": "string",
     "minLength": 1,
     "maxLength": 240,
     "description": "`confirm`: the words above the reason"
    },
    "tick": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/choice"
     },
     "maxItems": 40,
     "description": "`confirm`: things to tick when accepting"
    },
    "min": {
     "type": "integer",
     "minimum": 0,
     "description": "`confirm`: how many must be ticked"
    },
    "max": {
     "type": "integer",
     "minimum": 0,
     "description": "`confirm`: how many may be ticked"
    },
    "ticked": {
     "type": "array",
     "items": {
      "type": "string",
      "minLength": 1,
      "maxLength": 200
     },
     "maxItems": 40,
     "description": "`confirm`: ids that are ticked at first"
    },
    "questions": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/form_question"
     },
     "maxItems": 8,
     "minItems": 1,
     "description": "`questions`: the questions"
    },
    "cut": {
     "type": "boolean",
     "description": "`true`: the text shown is shortened, so the person should open the page first"
    }
   },
   "required": [
    "version",
    "type"
   ],
   "if": {
    "properties": {
     "type": {
      "const": "questions"
     }
    },
    "required": [
     "type"
    ]
   },
   "then": {
    "required": [
     "questions"
    ]
   }
  },
  "form_question": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the source's id for the question"
    },
    "prompt": {
     "type": "string",
     "minLength": 1,
     "maxLength": 1000,
     "description": "the question"
    },
    "note": {
     "type": "string",
     "minLength": 1,
     "maxLength": 500,
     "description": "help text"
    },
    "required": {
     "type": "boolean",
     "description": "`true`: it must be answered. Default `false`"
    },
    "mode": {
     "enum": [
      "single",
      "multi",
      "text"
     ],
     "description": "one choice, several choices, or typed text"
    },
    "options": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/choice"
     },
     "maxItems": 40,
     "description": "the choices"
    },
    "other": {
     "type": "boolean",
     "description": "`true`: the person may type an answer of their own. Default `false`"
    }
   },
   "required": [
    "id",
    "prompt",
    "mode"
   ]
  },
  "context": {
   "type": "object",
   "properties": {
    "page": {
     "$ref": "#/$defs/page",
     "description": "the project's page in the owner's notes"
    },
    "summary": {
     "type": "string",
     "minLength": 1,
     "maxLength": 600,
     "description": "what the project is, plain text"
    },
    "topics": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/topic"
     },
     "maxItems": 30,
     "description": "what is known about it, in order"
    }
   }
  },
  "topic": {
   "type": "object",
   "properties": {
    "name": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the topic"
    },
    "page": {
     "$ref": "#/$defs/page",
     "description": "its page"
    },
    "line": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "one line about it"
    }
   },
   "required": [
    "name"
   ]
  },
  "gone": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the id it was sent under"
    },
    "version": {
     "$ref": "#/$defs/version",
     "description": "higher than the last version you sent for this record"
    }
   },
   "required": [
    "id",
    "version"
   ],
   "description": "A record the source no longer has."
  },
  "listing": {
   "type": "object",
   "properties": {
    "started_at": {
     "$ref": "#/$defs/time",
     "description": "when the connector began to read the source for this listing, by its own clock"
    },
    "complete": {
     "type": "boolean",
     "description": "`true` only when every open record the source has is named here, in `records` or in `unread`"
    },
    "records": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/listed"
     },
     "maxItems": 5000,
     "description": "every open record, each id once. Finished ones may be named too"
    },
    "unread": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/record_id"
     },
     "maxItems": 5000,
     "description": "ids of the records this run saw but could not read. This listing never closes them, and they are not asked for"
    }
   },
   "required": [
    "started_at",
    "complete",
    "records"
   ]
  },
  "listed": {
   "type": "object",
   "properties": {
    "id": {
     "$ref": "#/$defs/record_id",
     "description": "the record's id"
    },
    "fingerprint": {
     "$ref": "#/$defs/fingerprint",
     "description": "the same fingerprint as in its `record.changed`"
    }
   },
   "required": [
    "id",
    "fingerprint"
   ]
  },
  "run": {
   "type": "object",
   "properties": {
    "outcome": {
     "enum": [
      "good",
      "partly_good",
      "failed",
      "off"
     ],
     "description": "how the run went"
    },
    "records": {
     "type": "integer",
     "minimum": 0,
     "maximum": 10000000,
     "description": "how many records the run read and the gateway has"
    },
    "unchanged": {
     "type": "boolean",
     "description": "`true` when nothing was read because nothing had changed"
    },
    "skipped": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/skipped"
     },
     "maxItems": 50,
     "description": "the records left out"
    },
    "skipped_total": {
     "type": "integer",
     "minimum": 0,
     "maximum": 10000000,
     "description": "how many were left out in all"
    },
    "reason": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "why a `failed` run failed"
    },
    "every_minutes": {
     "type": "integer",
     "minimum": 1,
     "maximum": 10080,
     "description": "how often the connector runs"
    },
    "started_at": {
     "$ref": "#/$defs/time",
     "description": "when this run started, by the connector's own clock"
    }
   },
   "required": [
    "outcome"
   ],
   "if": {
    "properties": {
     "outcome": {
      "const": "partly_good"
     }
    },
    "required": [
     "outcome"
    ]
   },
   "then": {
    "anyOf": [
     {
      "required": [
       "skipped"
      ],
      "properties": {
       "skipped": {
        "minItems": 1
       }
      }
     },
     {
      "required": [
       "skipped_total"
      ],
      "properties": {
       "skipped_total": {
        "minimum": 1
       }
      }
     }
    ]
   }
  },
  "skipped": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "the record"
    },
    "reason": {
     "type": "string",
     "minLength": 1,
     "maxLength": 200,
     "description": "why"
    }
   },
   "required": [
    "id",
    "reason"
   ]
  },
  "answer": {
   "type": "object",
   "properties": {
    "results": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/result"
     },
     "description": "one per message, in the order of the request"
    }
   },
   "required": [
    "results"
   ]
  },
  "result": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "description": "the message's id. Missing when it could not be read"
    },
    "status": {
     "enum": [
      "accepted",
      "older",
      "set_aside"
     ],
     "description": "what became of the message; see the table above"
    },
    "repeat": {
     "type": "boolean",
     "description": "`true`: this message was already here. The rest is the answer it got the first time"
    },
    "reason": {
     "type": "string",
     "description": "with `set_aside`: what is wrong, naming the field"
    },
    "version": {
     "$ref": "#/$defs/version",
     "description": "with `older`, about a record: the version the gateway holds"
    },
    "ignored": {
     "type": "array",
     "items": {
      "type": "string"
     },
     "description": "fields the gateway does not know, such as `record.colour`"
    },
    "send": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/asked"
     },
     "description": "answer to a `listing`: records to send now"
    },
    "closed": {
     "type": "integer",
     "minimum": 0,
     "description": "answer to a `listing`: how many records it closed"
    },
    "held": {
     "type": "integer",
     "minimum": 0,
     "description": "answer to a `listing`: how many it would have closed, but was held back"
    }
   },
   "required": [
    "status"
   ],
   "allOf": [
    {
     "if": {
      "properties": {
       "status": {
        "const": "set_aside"
       }
      },
      "required": [
       "status"
      ]
     },
     "then": {
      "required": [
       "reason"
      ]
     }
    }
   ]
  },
  "asked": {
   "type": "object",
   "properties": {
    "id": {
     "$ref": "#/$defs/record_id",
     "description": "the record's id"
    },
    "version": {
     "$ref": "#/$defs/version",
     "description": "the version the gateway holds. Missing when it holds none"
    }
   },
   "required": [
    "id"
   ]
  },
  "error": {
   "type": "object",
   "properties": {
    "error": {
     "type": "string",
     "description": "one word"
    },
    "detail": {
     "type": "string",
     "description": "one sentence for the person who reads the log"
    }
   },
   "required": [
    "error"
   ]
  },
  "take": {
   "type": "object",
   "properties": {
    "contract": {
     "const": 1,
     "description": "the version of this format"
    },
    "limit": {
     "type": "integer",
     "minimum": 1,
     "maximum": 50,
     "description": "at most this many. Default 10"
    }
   },
   "required": [
    "contract"
   ]
  },
  "commands": {
   "type": "object",
   "properties": {
    "commands": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/command"
     },
     "description": "oldest first"
    }
   },
   "required": [
    "commands"
   ]
  },
  "command": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "minLength": 1,
     "maxLength": 64,
     "pattern": "^[A-Za-z0-9_-]+$",
     "description": "the command's id. It is unique for good, so use it to recognise the command at the destination"
    },
    "kind": {
     "type": "string",
     "minLength": 1,
     "maxLength": 40,
     "examples": [
      "note",
      "answer",
      "send_back",
      "revise",
      "cancel",
      "merge",
      "close",
      "validate"
     ],
     "description": "what to do; see the table below"
    },
    "at": {
     "$ref": "#/$defs/time",
     "description": "when the owner gave it"
    },
    "expires_at": {
     "$ref": "#/$defs/time",
     "description": "do not act on it after this"
    },
    "lease": {
     "type": "string",
     "minLength": 1,
     "maxLength": 64,
     "description": "code of this taking. Send it back in your reports"
    },
    "lease_seconds": {
     "type": "integer",
     "minimum": 1,
     "description": "how long you hold it, counted from your request"
    },
    "unsure": {
     "type": "boolean",
     "description": "`true`: an earlier run may have carried it out already"
    },
    "from": {
     "type": "string",
     "description": "who gave it, `human:<name>`"
    },
    "record": {
     "$ref": "#/$defs/record_id",
     "description": "your record it is about, by your own id"
    },
    "about": {
     "$ref": "#/$defs/address",
     "description": "a record of another source it is about, such as the change to merge"
    },
    "relay_to": {
     "$ref": "#/$defs/address",
     "description": "a record of another source whose agent should hear of it too"
    },
    "text": {
     "type": "string",
     "minLength": 1,
     "maxLength": 2000,
     "description": "the owner's words"
    },
    "answer": {
     "$ref": "#/$defs/form_answer",
     "description": "only for `answer`: what was chosen, by id"
    },
    "task": {
     "$ref": "#/$defs/task",
     "description": "the task it was given on"
    }
   },
   "required": [
    "id",
    "kind",
    "at",
    "expires_at",
    "lease",
    "lease_seconds"
   ]
  },
  "form_answer": {
   "type": "object",
   "properties": {
    "form_version": {
     "type": "string",
     "description": "the form's `version` when it was answered"
    },
    "action": {
     "enum": [
      "accept",
      "reject",
      "respond"
     ],
     "description": "`accept` or `reject` a `confirm` form, `respond` to a `questions` form"
    },
    "ticked": {
     "type": "array",
     "items": {
      "type": "string"
     },
     "description": "with `accept`: ids of the ticked choices"
    },
    "reason": {
     "type": "string",
     "description": "with `reject`: the reason"
    },
    "questions": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/answered_question"
     },
     "description": "with `respond`: the answers"
    }
   },
   "required": [
    "form_version",
    "action"
   ]
  },
  "answered_question": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "description": "the question's id"
    },
    "options": {
     "type": "array",
     "items": {
      "type": "string"
     },
     "description": "ids of the chosen options"
    },
    "text": {
     "type": "string",
     "description": "the typed answer"
    }
   },
   "required": [
    "id"
   ]
  },
  "task": {
   "type": "object",
   "properties": {
    "key": {
     "type": "string",
     "description": "the task's key"
    },
    "summary": {
     "type": "string",
     "description": "its title"
    },
    "goal": {
     "type": "string",
     "description": "its goal"
    },
    "description": {
     "type": "string",
     "description": "its description, shortened"
    },
    "done_when": {
     "type": "array",
     "items": {
      "type": "string"
     },
     "description": "what must be true, one per line. `validate` asks to check these"
    },
    "url": {
     "type": "string",
     "description": "its page on the board"
    },
    "notes": {
     "type": "array",
     "items": {
      "type": "object",
      "properties": {
       "title": {
        "type": "string"
       },
       "ref": {
        "type": "string"
       }
      }
     },
     "description": "documents linked to it, each `{\"title\", \"ref\"}`"
    }
   },
   "required": [
    "key",
    "summary"
   ]
  },
  "command_report": {
   "type": "object",
   "properties": {
    "contract": {
     "const": 1,
     "description": "the version of this format"
    },
    "status": {
     "enum": [
      "delivered",
      "acted",
      "waiting",
      "unsure",
      "not_sent"
     ],
     "description": "what became of it"
    },
    "lease": {
     "type": "string",
     "minLength": 1,
     "maxLength": 64,
     "description": "the `lease` you got with the command. Needed for every status but `acted`"
    },
    "evidence": {
     "type": "string",
     "minLength": 1,
     "maxLength": 300,
     "description": "one line that says what you saw or did"
    },
    "reason": {
     "type": "string",
     "maxLength": 40,
     "pattern": "^[a-z_]+$",
     "description": "needed with `waiting` and `not_sent`; see the lists below"
    },
    "link": {
     "type": "string",
     "maxLength": 500,
     "pattern": "^https?://\\S+$",
     "description": "web page of what it became"
    },
    "ref": {
     "type": "string",
     "minLength": 1,
     "maxLength": 100,
     "description": "your own id for what it became"
    },
    "reply": {
     "type": "string",
     "minLength": 1,
     "maxLength": 4000,
     "description": "with `acted`: what the agent answered"
    },
    "reply_by": {
     "type": "string",
     "minLength": 1,
     "maxLength": 100,
     "description": "with `acted`: who answered"
    }
   },
   "required": [
    "contract",
    "status",
    "evidence"
   ],
   "allOf": [
    {
     "if": {
      "properties": {
       "status": {
        "enum": [
         "waiting",
         "not_sent"
        ]
       }
      },
      "required": [
       "status"
      ]
     },
     "then": {
      "required": [
       "reason"
      ]
     }
    },
    {
     "if": {
      "properties": {
       "status": {
        "not": {
         "const": "acted"
        }
       }
      },
      "required": [
       "status"
      ]
     },
     "then": {
      "required": [
       "lease"
      ]
     }
    }
   ]
  },
  "command_state": {
   "type": "object",
   "properties": {
    "status": {
     "enum": [
      "waiting",
      "unsure",
      "delivered",
      "acted",
      "not_sent"
     ],
     "description": "where the command stands now"
    }
   },
   "required": [
    "status"
   ]
  },
  "declaration": {
   "type": "object",
   "properties": {
    "contract": {
     "const": 1,
     "description": "the version of this format"
    },
    "name": {
     "type": "string",
     "minLength": 1,
     "maxLength": 60,
     "description": "the name the board shows"
    },
    "every_minutes": {
     "type": "integer",
     "minimum": 1,
     "maximum": 10080,
     "description": "how often it reads the source"
    },
    "commands": {
     "type": "array",
     "items": {
      "type": "string",
      "minLength": 1,
      "maxLength": 40
     },
     "description": "the kinds of command it accepts. `[]` for none"
    },
    "can_look_up": {
     "type": "boolean",
     "description": "`true`: it can find out at the destination whether a command was already carried out. Needed when it accepts any"
    }
   },
   "required": [
    "contract",
    "name",
    "every_minutes",
    "commands"
   ],
   "if": {
    "properties": {
     "commands": {
      "minItems": 1
     }
    },
    "required": [
     "commands"
    ]
   },
   "then": {
    "required": [
     "can_look_up"
    ]
   }
  },
  "delivered_command": {
   "type": "object",
   "properties": {
    "id": {
     "type": "string",
     "description": "the command's id"
    },
    "kind": {
     "type": "string",
     "description": "what it was"
    },
    "record": {
     "$ref": "#/$defs/record_id",
     "description": "your record it was about"
    },
    "delivered_at": {
     "$ref": "#/$defs/time",
     "description": "when you reported it as delivered"
    },
    "link": {
     "type": "string",
     "description": "the `link` you reported"
    },
    "ref": {
     "type": "string",
     "description": "the `ref` you reported"
    }
   },
   "required": [
    "id",
    "kind",
    "delivered_at"
   ]
  },
  "delivered_commands": {
   "type": "object",
   "properties": {
    "commands": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/delivered_command"
     },
     "description": "newest first"
    }
   },
   "required": [
    "commands"
   ]
  }
 }
}""")
