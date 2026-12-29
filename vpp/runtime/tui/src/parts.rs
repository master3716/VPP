//! Draws every ready-made part: one function for each word. Fixed code that ships with the V++ compiler.
//! A line with .edit() gets a changed copy of one of these functions.
use ratatui::{
    buffer::Buffer,
    layout::{Constraint, Layout, Rect},
    style::{Modifier, Style},
    text::{Line, Span},
    widgets::{Clear, Gauge, Paragraph, Row, StatefulWidget, Table, TableState, Widget},
};

use crate::engine::*;

// ---- text ----
pub fn heading(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Heading(text) = item else { return };
    Paragraph::new(Line::styled(format!(" {}", cx.case(text)), cx.strong(cx.theme.accent))).alignment(cx.align).render(area, buf);
}

pub fn subheading(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Subheading(text) = item else { return };
    Paragraph::new(Line::styled(format!(" {}", cx.case(text)), cx.strong(cx.theme.text))).alignment(cx.align).render(area, buf);
}

pub fn text(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Text(text) = item else { return };
    let mut lines: Vec<Line> = text.lines().flat_map(|l| wrap(cx.rich(l), area.width.saturating_sub(2))).collect();
    for l in &mut lines { l.spans.insert(0, Span::raw(" ")); }
    Paragraph::new(lines).alignment(cx.align).render(area, buf);
}

pub fn list(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::List { items, steps } = item else { return };
    let mut lines = vec![];
    for (i, text) in items.iter().enumerate() {
        let mark = if *steps { format!(" {:>2}. ", i + 1) } else { "  • ".into() };
        let (wide, mut first) = (mark.chars().count(), true);
        for mut line in wrap(cx.rich(text), area.width.saturating_sub(wide as u16)) {
            let start = if first { Span::styled(mark.clone(), Style::new().fg(cx.theme.primary)) } else { Span::raw(" ".repeat(wide)) };
            line.spans.insert(0, start);
            lines.push(line);
            first = false;
        }
    }
    Paragraph::new(lines).render(area, buf);
}

pub fn code(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Code { code, title } = item else { return };
    let title = if title.is_empty() { String::new() } else { format!(" {title} ") };
    Paragraph::new(code.lines().map(|l| Line::styled(format!(" {l}"), Style::new().fg(cx.theme.accent))).collect::<Vec<_>>()).block(cx.frame(title)).render(area, buf);
}

pub fn note(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Note { text, kind } = item else { return };
    let (word, color) = match *kind { "warning" => ("Warning", cx.theme.danger), "success" => ("Done", cx.theme.accent), _ => ("Note", cx.theme.primary) };
    let mut lines = wrap(cx.rich(text), area.width.saturating_sub(4));
    for l in &mut lines { l.spans.insert(0, Span::raw(" ")); }
    Paragraph::new(lines).block(cx.frame(format!(" {} ", cx.case(word))).border_style(Style::new().fg(color)).title_style(cx.strong(color))).render(area, buf);
}

pub fn quote(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Quote { text, by } = item else { return };
    let bar = || Span::styled(" ▌ ", Style::new().fg(cx.theme.primary));
    let mut lines = wrap(cx.rich(text), area.width.saturating_sub(3));
    if !by.is_empty() { lines.push(Line::styled(format!("— {by}"), Style::new().fg(cx.theme.muted))); }
    for l in &mut lines { l.spans.insert(0, bar()); }
    Paragraph::new(lines).render(area, buf);
}

pub fn badge(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Badge(text) = item else { return };
    Paragraph::new(Line::from(vec![Span::raw(" "), cx.badge(text)])).alignment(cx.align).render(area, buf);
}

pub fn divider(cx: &Cx, _item: &Item, area: Rect, buf: &mut Buffer) {
    Paragraph::new("─".repeat(area.width as usize)).style(Style::new().fg(cx.theme.border)).render(area, buf);
}

pub fn lines(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Lines { head, rows } = item else { return };
    let body = rows.iter().map(|r| Row::new(r.iter().map(|c| cx.rich(c))));
    Widget::render(Table::new(body, head.iter().map(|_| Constraint::Fill(1))).header(Row::new(head.iter().map(|h| cx.case(h))).style(cx.strong(cx.theme.muted))).block(cx.frame(String::new())), area, buf);
}

pub fn hero(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Hero { title, text, .. } = item else { return };
    let mut lines = vec![Line::default(), Line::styled(cx.case(title), cx.strong(cx.theme.primary))];
    if !text.is_empty() { lines.extend(wrap(cx.rich(text).style(Style::new().fg(cx.theme.muted)), area.width.saturating_sub(4))); }
    Paragraph::new(lines).centered().render(area, buf);
}

// ---- actions ----
pub fn button(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Button { text, .. } = item else { return };
    let look = if cx.on { Style::new().fg(cx.theme.on_primary).bg(cx.theme.primary) } else { Style::new().fg(cx.theme.primary).bg(cx.theme.border) };
    let side = if cx.on { ("› ", " ‹") } else { ("  ", "  ") };
    Paragraph::new(Line::from(vec![Span::raw(" "), Span::styled(format!("{}{}{}", side.0, cx.case(text), side.1), cx.bold(look))])).alignment(cx.align).render(area, buf);
}

pub fn link(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Link { text, .. } = item else { return };
    let look = Style::new().fg(if cx.on { cx.theme.on_primary } else { cx.theme.primary }).add_modifier(Modifier::UNDERLINED);
    Paragraph::new(Line::from(vec![Span::raw(" "), Span::styled(*text, if cx.on { look.bg(cx.theme.primary) } else { look })])).alignment(cx.align).render(area, buf);
}

pub fn form(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Form { data, .. } = item else { return };
    let mut lines = cx.fields(*data, cx.form);
    match cx.form {
        Some(form) => lines.push(Line::styled(form.error.clone(), Style::new().fg(cx.theme.danger))),
        None => lines.push(Line::styled(if cx.on { "  Press Enter to fill this in" } else { "" }, Style::new().fg(cx.theme.muted))),
    }
    Paragraph::new(lines).block(cx.frame(format!(" Add {} ", cx.data[*data].name.to_lowercase()))).render(area, buf);
}

// ---- rows ----
pub fn table(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Table { data, columns, .. } = item else { return };
    let (d, rows) = (&cx.data[*data], cx.visible(item));
    let block = cx.frame(format!(" {} ({}) ", cx.case(d.name), rows.len()));
    if rows.is_empty() { return Paragraph::new(cx.nothing()).block(block).render(area, buf); }
    let cols: Vec<&Field> = columns.iter().filter_map(|c| d.fields.iter().find(|f| f.name == *c)).collect();
    let title = cols.iter().position(|c| c.name == d.title).unwrap_or(0);
    let body: Vec<Row> = rows.iter().map(|r| {
        let change = cx.change(r);
        let cells = cols.iter().enumerate().map(|(i, c)| cx.value(c, r, &change, i == title));
        Row::new(cells.collect::<Vec<_>>()).style(change.color.map(|c| Style::new().fg(c)).unwrap_or_default())
    }).collect();
    let widths: Vec<Constraint> = cols.iter().map(|c| match c.kind {
        Kind::Bool => Constraint::Length(c.label.chars().count().max(4) as u16),
        Kind::Text | Kind::Long => Constraint::Fill(2),
        _ => Constraint::Fill(1),
    }).collect();
    let high = area.height.saturating_sub(3) as usize;
    let mut state = TableState::default().with_selected(cx.at).with_offset((cx.at + 1).saturating_sub(high));
    let chosen = if cx.on { Style::new().fg(cx.theme.on_primary).bg(cx.theme.primary) } else { Style::new() };
    StatefulWidget::render(Table::new(body, widths).header(Row::new(cols.iter().map(|c| cx.case(c.label))).style(cx.strong(cx.theme.muted))).row_highlight_style(chosen).block(block), area, buf, &mut state);
}

pub fn cards(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Cards { data, columns, .. } = item else { return };
    let (d, rows) = (&cx.data[*data], cx.visible(item));
    if rows.is_empty() { return Paragraph::new(cx.nothing()).block(cx.frame(format!(" {} ", cx.case(d.name)))).render(area, buf); }
    let cols: Vec<&Field> = columns.iter().filter(|c| **c != d.title).filter_map(|c| d.fields.iter().find(|f| f.name == *c)).collect();
    let across = (area.width / 34).max(1) as usize;
    let high = cols.len() as u16 + 2;
    let fit = (area.height / high).max(1) as usize;
    let skip = (cx.at / across + 1).saturating_sub(fit);
    for (line, row) in rows.chunks(across).enumerate().skip(skip).take(fit) {
        let y = area.y + (line - skip) as u16 * high;
        let spots = Layout::horizontal(vec![Constraint::Fill(1); across]).split(Rect { y, height: high.min(area.bottom().saturating_sub(y)), ..area });
        for (i, r) in row.iter().enumerate() {
            let change = cx.change(r);
            let color = change.color.unwrap_or(cx.theme.text);
            let mut title = vec![Span::raw(" "), Span::styled(change.words(d.title).unwrap_or_else(|| cx.cell(d.field(d.title), r)), cx.strong(color)), Span::raw(" ")];
            if let Some(b) = &change.badge { title.push(cx.badge(b)); title.push(Span::raw(" ")); }
            let lines: Vec<Line> = cols.iter().map(|c| {
                let mut line = cx.value(c, r, &change, false);
                line.spans.insert(0, Span::styled(format!(" {:<11} ", c.label), Style::new().fg(cx.theme.muted)));
                line
            }).collect();
            let edge = if cx.on && line * across + i == cx.at { cx.theme.primary } else { cx.theme.border };
            Paragraph::new(lines).block(cx.frame(String::new()).title(Line::from(title)).border_style(Style::new().fg(edge))).render(spots[i], buf);
        }
    }
}

pub fn board(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Board { data, by, .. } = item else { return };
    let d = &cx.data[*data];
    let lanes = d.field(by).choices;
    let spots = Layout::horizontal(vec![Constraint::Fill(1); lanes.len()]).split(area);
    for (n, lane) in lanes.iter().enumerate() {
        let rows = cx.lane(item, n);
        let here = cx.on && n == cx.column;
        let high = area.height.saturating_sub(2) as usize;
        let skip = if here { (cx.at + 1).saturating_sub(high) } else { 0 };
        let lines: Vec<Line> = rows.iter().enumerate().skip(skip).map(|(i, r)| {
            let change = cx.change(r);
            let look = if here && i == cx.at { Style::new().fg(cx.theme.on_primary).bg(cx.theme.primary) } else { Style::new().fg(change.color.unwrap_or(cx.theme.text)) };
            let mut line = cx.value(d.field(d.title), r, &change, true);
            line.spans.insert(0, Span::raw(" "));
            line.style(look)
        }).collect();
        let edge = if here { cx.theme.primary } else { cx.theme.border };
        Paragraph::new(lines).block(cx.frame(format!(" {} ({}) ", cx.case(lane), rows.len())).border_style(Style::new().fg(edge))).render(spots[n], buf);
    }
}

pub fn ranking(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Ranking { data, by, .. } = item else { return };
    let (d, groups) = (&cx.data[*data], cx.groups(item));
    let Some((id, name)) = groups.get(cx.column) else {
        return Paragraph::new(" There is nothing to rank yet.").style(Style::new().fg(cx.theme.muted)).block(cx.frame(format!(" {} ", cx.case(d.name)))).render(area, buf);
    };
    let title = if groups.len() > 1 { format!(" ‹ {name} › {} of {} ", cx.column + 1, groups.len()) } else { format!(" {name} ") };
    let rows = cx.standings(item, *id);
    let points = |r: &Record| r.get(*by).and_then(|v| v.as_i64()).unwrap_or(0);
    let top = rows.first().map(|r| points(r)).unwrap_or(0).max(1);
    let wide = (area.width as usize).saturating_sub(40).min(40);
    let skip = (cx.at + 1).saturating_sub(area.height.saturating_sub(2) as usize);
    let lines: Vec<Line> = rows.iter().enumerate().skip(skip).map(|(i, r)| {
        let change = cx.change(r);
        let place = 1 + rows.iter().filter(|x| points(x) > points(r)).count();
        let medal = match place { 1 => cx.theme.accent, 2 | 3 => cx.theme.primary, _ => cx.theme.muted };
        let who = change.words(d.title).unwrap_or_else(|| cx.cell(d.field(d.title), r));
        let mut spans = vec![Span::styled(format!(" {place:>2} "), cx.strong(medal)), Span::styled(format!("{who:<18}"), Style::new().fg(change.color.unwrap_or(cx.theme.text))),
            Span::styled(format!("{:>6} ", points(r)), cx.strong(cx.theme.primary)), Span::styled("█".repeat(points(r).max(0) as usize * wide / top as usize), Style::new().fg(medal))];
        if let Some(b) = &change.badge { spans.push(Span::raw(" ")); spans.push(cx.badge(b)); }
        let line = Line::from(spans);
        if cx.on && i == cx.at { line.style(Style::new().bg(cx.theme.border)) } else { line }
    }).collect();
    Paragraph::new(if lines.is_empty() { vec![cx.nothing()] } else { lines }).block(cx.frame(title)).render(area, buf);
}

// ---- numbers ----
pub fn stat(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Stat { label, data, filter } = item else { return };
    let count = cx.rows[*data].iter().filter(|r| hits(r, filter)).count();
    Paragraph::new(vec![Line::styled(count.to_string(), cx.strong(cx.theme.primary)), Line::styled(cx.case(label), Style::new().fg(cx.theme.muted))])
        .centered().block(cx.frame(String::new())).render(area, buf);
}

pub fn gauge(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Gauge { label, data, filter } = item else { return };
    let (all, count) = (cx.rows[*data].len(), cx.rows[*data].iter().filter(|r| hits(r, filter)).count());
    let part = if all == 0 { 0.0 } else { count as f64 / all as f64 };
    Gauge::default().ratio(part).label(format!("{count} of {all}")).gauge_style(Style::new().fg(cx.theme.primary).bg(cx.theme.border)).block(cx.frame(format!(" {} ", cx.case(label)))).render(area, buf);
}

pub fn chart(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Chart { data, by } = item else { return };
    let field = cx.data[*data].field(by);
    let count = |k: &str| cx.rows[*data].iter().filter(|r| hits(r, &[(*by, k)])).count();
    let top = field.keys().iter().map(|k| count(k)).max().unwrap_or(0).max(1);
    let wide = (area.width as usize).saturating_sub(20);
    let lines: Vec<Line> = field.keys().iter().map(|k| Line::from(vec![
        Span::styled(format!(" {:<11}", match *k { "true" => "yes", "false" => "no", k => k }), Style::new().fg(cx.theme.muted)),
        Span::styled("█".repeat(count(k) * wide / top), Style::new().fg(cx.theme.primary)), Span::raw(format!(" {}", count(k)))])).collect();
    Paragraph::new(lines).block(cx.frame(format!(" {} by {} ", cx.case(cx.data[*data].name), field.label.to_lowercase()))).render(area, buf);
}

pub fn command(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let Item::Command { title, run, .. } = item else { return };
    Paragraph::new(cx.output(run)).block(cx.frame(format!(" {} ", cx.case(title)))).render(area, buf);
}

/// How many lines a part needs at this width. 0 takes the room that is left.
pub fn height(cx: &Cx, item: &Item, width: u16) -> u16 {
    let long = |text: &str, less: u16| text.lines().map(|l| wrap(cx.rich(l), width.saturating_sub(less)).len() as u16).sum::<u16>();
    match item {
        Item::Heading(_) | Item::Subheading(_) | Item::Badge(_) | Item::Divider => 1,
        Item::Button { .. } | Item::Link { .. } => 1,
        Item::Text(text) => long(text, 2) + 1,
        Item::List { items, .. } => items.iter().map(|t| long(t, 5)).sum(),
        Item::Code { code, .. } => code.lines().count() as u16 + 2,
        Item::Note { text, .. } => long(text, 4) + 2,
        Item::Quote { text, by } => long(text, 3) + !by.is_empty() as u16,
        Item::Lines { rows, .. } => rows.len() as u16 + 3,
        Item::Hero { text, .. } => 3 + if text.is_empty() { 0 } else { long(text, 4) },
        Item::Stat { .. } => 4,
        Item::Gauge { .. } => 3,
        Item::Chart { data, by } => cx.data[*data].field(by).keys().len() as u16 + 2,
        Item::Form { data, .. } => cx.data[*data].fields.len() as u16 + 3,
        _ => 0,
    }
}

/// The function that draws a part, unless its line has .edit().
pub fn draw(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer) {
    let f: Draw = match item {
        Item::Heading(_) => heading, Item::Subheading(_) => subheading, Item::Text(_) => text, Item::List { .. } => list, Item::Code { .. } => code,
        Item::Note { .. } => note, Item::Quote { .. } => quote, Item::Badge(_) => badge, Item::Divider => divider, Item::Lines { .. } => lines,
        Item::Hero { .. } => hero, Item::Button { .. } => button, Item::Link { .. } => link, Item::Form { .. } => form, Item::Table { .. } => table,
        Item::Cards { .. } => cards, Item::Board { .. } => board, Item::Ranking { .. } => ranking, Item::Stat { .. } => stat, Item::Gauge { .. } => gauge,
        Item::Chart { .. } => chart, Item::Command { .. } => command,
        _ => return,
    };
    f(cx, item, area, buf);
}

pub fn popup(cx: &Cx, area: Rect, lines: Vec<Line<'static>>, title: String, buf: &mut Buffer) {
    Clear.render(area, buf);
    Paragraph::new(lines).style(Style::new().bg(cx.theme.background).fg(cx.theme.text)).block(cx.frame(title).border_style(Style::new().fg(cx.theme.primary))).render(area, buf);
}
