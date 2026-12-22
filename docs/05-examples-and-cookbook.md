# 05 — Sample Programs & Cookbook

Every program below is valid **Stak v1.0** with its exact **Python 3 equivalent** side-by-side. Use these programs both to feel the ergonomics of Stak and as **end-to-end integration test fixtures** when building the transpiler.

---

## 1. FizzBuzz (1 to 30)

### Stak (`fizzbuzz.sk`)
```stak
;; Convert an integer to its FizzBuzz label
[
  :n
  n 15 % 0 == [ "FizzBuzz" ] [
    n 3 % 0 == [ "Fizz" ] [
      n 5 % 0 == [ "Buzz" ] [ n >s ] ?:
    ] ?:
  ] ?:
] ( n:int -- label:str ) =: FizzLabel

1 30 ..= [ FizzLabel << ] !:
```

### Python 3 Equivalent
```python
def fizz_label(n: int) -> str:
    if n % 15 == 0:
        return "FizzBuzz"
    elif n % 3 == 0:
        return "Fizz"
    elif n % 5 == 0:
        return "Buzz"
    return str(n)

for n in range(1, 31):
    print(fizz_label(n))
```

---

## 2. Data Pipeline: Filter, Map, Fold & Sort

Take a list of user maps, keep adults (`age >= 18`), format `"Name (age)"` strings sorted oldest-first, and compute the average adult age.

### Stak (`pipeline.sk`)
```stak
{
  %{ "name" "Ada"   "age" 36 }
  %{ "name" "Lin"   "age" 15 }
  %{ "name" "Grace" "age" 42 }
  %{ "name" "Alan"  "age" 29 }
} :users

;; Filter adults, sort descending by age
users [ .age 18 >= ] ?~ [ .age ] ^> :adults

;; Format labels and join with ", "
adults [ :u "{u .name} ({u .age})" ] ~: ", " ++ :summary
"Adults: {summary}" <<

;; Average age using fold (/)
adults [ .age ] ~: 0 [ + ] / adults # / :avg
"Average age: {avg}" <<
```

### Python 3 Equivalent
```python
users = [
    {"name": "Ada", "age": 36},
    {"name": "Lin", "age": 15},
    {"name": "Grace", "age": 42},
    {"name": "Alan", "age": 29},
]
adults = sorted([u for u in users if u["age"] >= 18], key=lambda u: u["age"], reverse=True)
summary = ", ".join(f"{u['name']} ({u['age']})" for u in adults)
print(f"Adults: {summary}")
avg = sum(u["age"] for u in adults) / len(adults)
print(f"Average age: {avg}")
```

---

## 3. Records, Closures & Recursive Word

### Stak (`geometry.sk`)
```stak
{ "x" "y" } ^= Vec
"math" =% MATH

;; Add two Vec records (returns new Vec)
[
  :b :a
  a .x b .x +
  a .y b .y +
  ^Vec
] ( a:Vec b:Vec -- sum:Vec ) =: VecAdd

;; Euclidean norm via Python's math.sqrt
[
  :v
  v .x 2 ** v .y 2 ** + :sq
  { sq } MATH .sqrt>>
] ( v:Vec -- len:float ) =: Norm

1 2 ^Vec 2 2 ^Vec VecAdd :p
"p = {p}, |p| = {p Norm}" <<    ;; p = ^Vec{x=3, y=4}, |p| = 5.0

;; Closure counter using a captured mutable local
[ 0 ::n [ n 1 + .. :=n ] ] ( -- tick:quot ) =: MakeCounter
MakeCounter :next
@next <<   ;; 1
@next <<   ;; 2
@next <<   ;; 3
```

---

## 4. Interactive RPN Calculator (Loops, Regex & Error Trapping)

### Stak (`calc.sk`)
```stak
{ } :mem   ;; mutable stack list (mutated explicitly with !<+ and !<-)

[
  :tok
  tok '^-?[0-9]+(\.[0-9]+)?$' /? [
    mem tok >f !<+ ^!
  ] ?.

  ;; Binary ops pop b then a from mem
  mem # 2 < [ "Not enough operands for '{tok}'" !! ] ?.
  mem !<- :b
  mem !<- :a

  tok "+" == [ mem a b + !<+ ^! ] ?.
  tok "-" == [ mem a b - !<+ ^! ] ?.
  tok "*" == [ mem a b * !<+ ^! ] ?.
  tok "/" == [ mem a b / !<+ ^! ] ?.
  "Unknown operator: {tok}" !!
] ( tok:str -- ) =: EvalTok

"RPN Calculator (type 'q' to quit)" <<
#1 ::running

[ running ] [
  "calc> " ?>p :line
  line #_ == line "q" == || [
    #0 :=running
  ] [
    [
      line ~| '\s+' /| [ # 0 > ] ?~ [ EvalTok ] !:
      "  => {mem}" <<
    ] [
      "Error: {_err .msg}" <!
    ] !?
  ] ?:
] @:
```

*Trace note:* `mem` is an immutable local holding a reference to a Python `list`, mutated explicitly via `!<+` (push) and `!<-` (pop). If the user divides by zero (`0 /`) or types an unknown token, `!?` catches the error cleanly and prints `_err .msg` to stderr without crashing the loop.

---

## 5. CLI JSON Log Analyzer (Args, Files, JSON, Shell-Ready)

Reads a JSON array of log entries from `_args 0 $`, counts entries per level, and prints the 3 slowest `ERROR` entries.

### Stak (`logs.sk`)
```stak
_args # 1 < [
  "Usage: stak run logs.sk <logfile.json>" <!
  1 !#
] ?.

_args 0 $ :path
path $? ! [ "File not found: {path}" <! 1 !# ] ?.

path $< %< :entries
"Loaded {entries #} log entries." <<

;; Count entries by level using a mutable map
%{ } :counts
entries [
  .level :lvl
  counts lvl counts lvl ~= [ counts lvl $ ] [ 0 ] ?: 1 + !:=
] !:

"Counts: {counts %>>}" <<

;; Top 3 slowest ERROR entries
entries
  [ .level "ERROR" == ] ?~
  [ .ms ] ^>
  0 3 $:
  [ :e "[{_i 1 +}] {e .ms}ms — {e .msg}" << ] !:
```

---

## 6. Multi-File Modules & Directory Regex Scanner

### Helper Module (`./text.sk`)
```stak
;; Exported constant & helper word
'TODO:\s*(.+)$' :TODO_PAT

[
  :content
  content "\n" /
  [ :line
    line TODO_PAT /? [ "{_i 1 +}: {line ~|}" ] [ #_ ] ?:
  ] ~:
  [ #_ != ] ?~
] ( content:str -- hits:list ) =: FindTodos
```

### Main Script (`scan.sk`)
```stak
"./text.sk" => TEXT

_args # 0 > [ _args 0 $ ] [ _cwd ] ?: :dir
dir $* [ '\.sk$' /? ] ?~ :files

files [
  :name
  dir name $/ $< TEXT.FindTodos :hits
  hits # 0 > [
    "=== {name} ({hits #}) ===" <<
    hits [ :h "  {h}" << ] !:
  ] ?.
] !:
```

---

## 7. Seamless Python 3 FFI (Standard Library + Callback)

Demonstrates importing Python modules (`=%`), calling positional (`>>`) and keyword (`%>`) methods, and passing a Stak quotation directly as a Python callback!

### Stak (`py_bridge.sk`)
```stak
"datetime"    =% DT
"collections" =% COLL
"re"          =% RE

;; Current UTC timestamp via chained 0-arg Python methods
DT .datetime .now> .isoformat> :now
"Timestamp: {now}" <<

;; Word frequency using Python's collections.Counter
"the quick brown fox jumps over the lazy dog the fox" " " / :words
{ words } COLL .Counter>> :counter
{ 3 } counter .most_common>> <<

;; Pass a Stak quotation directly as a Python re.sub replacement callback!
;; Python calls the quotation with 1 arg (the re.Match object); we return uppercase match.
{ '[a-z]+' [ .group> ~^ ] "hello stak 123 world" } RE .sub>> <<
;; Prints: HELLO STAK 123 WORLD
```
