# Game Night

Scores for the board games you play with friends. Written in [V++](https://github.com/master3716/VPP).

```sh
vpp run
```

Start Docker first, because the app stores data. Then open http://localhost:8080 and **register right away**: the first account becomes the admin.

## Who can do what

| | Look | Change scores and players | Rename a table | Add and delete tables and games | Choose admins |
| --- | --- | --- | --- | --- | --- |
| Anyone with the link | yes | | | | |
| Admin of a table | yes | in that table | that table | | |
| Admin of the app | yes | everywhere | everywhere | yes | yes |

- To make someone an admin of the app, open **Manage** and look under **People**.
- To make someone an admin of one table, open the table, then **Who can change this board**.
- They need an account first. Friends who only look do not.

## The files

- `main.vpp`: the name, the colors, and which files belong to the app
- `data.vpp`: games, tables and scores
- `backend.vpp`: who may change what
- `web.vpp`: the pages
