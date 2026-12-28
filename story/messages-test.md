---
choices:
    - label: Close the chat for the night
      to: messages-test-2
choices_from: _shared/menu
sets: messages-demo
message-pov: You
message-title: The nightly deploy chat
---

# How do I write a chat with edits and reactions

Every marker in the thread below is real: typing indicators, sends landing out of order, edits, deletes, a reply, reactions, dividers and receipts - watch it the way you would watch a real chat

Mira opens the thread on Tuesday morning

/message Mira morning! the deploy went green overnight

/message Mira standup in ten?

You answer while the others keep typing

/message-unsent You one sec - grabbing coffee

/message Rowan coffee before standup is a personality trait

/message Mira it absolutely is

/message You back - what did I miss?

Your send resolves its own typing bubble wherever it sits, so the incoming messages passed over it without hiding it

Two of them start typing at once, and their sends land in their own order

/message-unsent Mira one sec, checking the board

/message-unsent Rowan hmm, the queue looks long

/message Rowan queue's clear - taking the standup notes

/message Mira and I'll take the board

The flaky test comes up again, and you go looking while the chat keeps moving

/message Rowan nightly failed again - the sleep race

/message-unsent You five minutes, looking

/message Mira I'll grab the board

/message Rowan grabbing standup notes

/message Mira standup moved to 10

/message Rowan docs are being weird too

/anchor docs

/target docs

Your indicator sat through four incoming messages; the send still finds it by name, and the standing target never redirects it

/message You found it - the flaky test was a sleep race in the teardown

Then the pipeline objects

/message Mira PR 404 needs a second look

/anchor pr404

/message Rowan already left two comments

/anchor comments

/message Mira perfect - merging now

/reply comments

/message Rowan wait - CI is red on the migration

/message Mira checking now

/target pr404

/edit actually - hold the merge until CI is green

That edit landed on the anchored message from before the reply, not on the nearest one, and it wears the (edited) tag for it

/message You standup notes live in the shared doc now

/edit standup notes live in the shared doc - link pinned at the top

/read

Your receipt tag under the newest message of yours flips from Delivered to Read; the next send of yours starts at Delivered again

/day Wednesday

/time 10:02 AM

The thread picks up the next day, mid-conversation

/message Rowan the old migration script - still around?

/message Mira deleted it last week

/delete

With no text the tombstone wears the fixed chrome line; the next one carries its own

/message Mira and the march cache notes?

/delete the cache notes never happened

/message Mira the hotfix shipped - drinks on me

/react 🎉

/react Rowan 🍻

A reaction is an emoji plus the reactor in their colour, and the same emoji from the same reactor twice stays one chip

/pov Mira /image demo-room.png this was the thread at full volume

A picture rides above its caption inside the same bubble, so it groups and merges like any other message

/message-unsent Mira one more thing

/delete

A pure indicator deleted before it ever sent leaves the thread entirely - the author line it introduced goes with it

/message-deleted Rowan

/message-deleted Mira from the old group chat - nobody remembers the passcode

A flashback tombstone draws directly with no message above it; the fixed line or its own text both work

/message-unsent Rowan ok so hear me out

/message Mira night then?

/message Rowan

A bare send keeps the draft the indicator was showing, exactly as typed

/message You night - see you tomorrow

/message-unsent Mira ok so about tomorrow...

The scene cuts away mid-typing - a draft may dangle when the walk ends, which the build allows

## Back to the menu
