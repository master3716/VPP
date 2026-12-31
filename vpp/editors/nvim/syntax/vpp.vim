" Colors for V++ scripts
if exists("b:current_syntax")
  finish
endif

syn match vppOperator "[|?=]"
syn match vppNumber "\<\d\+\%(\.\d\+\)\?\%([a-z]\+\|%\)\?"
syn keyword vppBoolean yes no true false
syn match vppWord "\<[a-z][A-Za-z0-9-]*\ze("
syn match vppWord "^\s*\zs[a-z][a-z-]*\ze:\s*$"
syn match vppField "^\s\+\zs[a-z][a-z0-9_]*\ze:\s*\S"
syn match vppMod "\.[a-z][a-z_]*"
syn match vppName "\<[A-Z][A-Za-z0-9]*\>"
syn match vppKeyword "^\%(with\|data\|app\|include\|UI\)\>"
syn match vppKeyword "^\s*UI\ze\."
syn match vppTarget "\%(^with\s\+\)\@<=\%(people\|rules\|pages\|backend\|web-ui\|helm\|host\|tui\|tests\)\>"
syn match vppEscape "\\." contained
syn region vppString start=+"+ skip=+\\.+ end=+"+ oneline contains=vppEscape
syn region vppString start=+"""+ end=+"""+
syn match vppComment "#.*$" contains=@Spell

hi def link vppOperator Operator
hi def link vppNumber Number
hi def link vppBoolean Boolean
hi def link vppWord Function
hi def link vppField Identifier
hi def link vppMod Special
hi def link vppName Type
hi def link vppKeyword Keyword
hi def link vppTarget Constant
hi def link vppEscape SpecialChar
hi def link vppString String
hi def link vppComment Comment

syn sync fromstart
let b:current_syntax = "vpp"
