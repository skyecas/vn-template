---
revisit: false
choices_from: _shared/menu
message-pov: You
---

Here is how messages read like a chat

Put `/message (name)` in front of a line and it renders as that speaker

/message You this is a pretty cool message

/message author I would say so yes

/message You You can send multiple messages in series

/message You they stack cleanly, one after another

/message You and a long message wraps onto several lines without breaking the layout

Regular text splits up the thread between messages

The colours of messages mirror the POV colours for every speaker, so make sure to add that to the `povColours` config option if you don't want it chosen randomly!

/message author2 you can even have group chats of a sort

/message author wow, that's cool

/message-unsent You What about a message I've typed but not sent? `message-unsent` shows exactly that!

By default the messages take their POV from the first speaker

If, however, you would like to change that, assign the `message-pov: (name)` metadata to the story; the same works with the `pov: (name)` metadata

The `/message-unsent (name)` command only works for the message-pov person - other people in a conversation can't see what you haven't sent!

/message-title fun chat time

/message author2 You can even title the messages if you want

/message author you just have to add `/message-title (title)` before the group

/message You however, this will only carry to the next messages list, so you'll have to redefine it every single time

/message author2 Unless, of course, you specify message-title in the story metadata, where that will be used if none is given!
