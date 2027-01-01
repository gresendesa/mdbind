# MdBind 1.7.0

A new project starts with the rules of its method, written as laws that you can change, and with an official language.

Projects that already exist work as before. Nothing changes in their files until a person approves it.

## New

- **Laws:** each template brings its rules written, in English and in Brazilian Portuguese: how the memory is kept, how work
  sessions go, how records are named, when work is finished, and others for each method. The constitution lists them, and
  other records can cite any article.
- **You decide:** in the conversation with the agent, or in `mdb init`, you see one line for each law, and keep it or change it.
  Before the creation, you see the constitution and each law that changed.
- **Official language:** it is asked when the project is created, and written as a rule.
- **Projects that exist:** an agent can propose the laws, with `laws_preview` and `laws_adopt`, or you can use `mdb laws`. No rule is
  removed, and nothing is written before the approval.
- **Dashboard:** the laws open beside the constitution, with a menu.

See [the guide to the constitution and the laws](constitution.md).

## Changed

- On the server, a new project needs a language: a program that creates projects must send `language`.
- A law changes on the server only with the name of who approved it, also when the constitution is flexible.
- The constitution no longer asks about finished work and sprints: these are laws now. Answers in the format of 1.6.0 are kept, at
  the end of the respective law.
- When a law changes the format of the IDs, the new project follows it.

## Fixed

- **Update a server that several people write to:** a member with permission to write could make the server stop answering with one
  special change to a constitution.
- A constitution saved with the line breaks of Windows was not protected by its own rules of change. Now it is.
- An invalid character in an answer returned an internal error, and not an explanation.
- Characters that nobody can see are refused in the constitution and in the laws, because a person would approve them without knowing.

## Good to know

- The server cannot know whether a person really read and approved a text: it records the name that it receives.
- An immutable constitution cannot list the laws of a project that exists; they enter without the list.
- The command schema is 1.9. The commands of 1.6.0 go on working, except for the language of a new project.
