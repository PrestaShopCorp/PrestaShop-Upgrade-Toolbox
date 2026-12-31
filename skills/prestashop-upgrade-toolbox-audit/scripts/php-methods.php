<?php
// Helper for override-map.py — prints, as JSON, the class declared in a PHP file, what it extends,
// and every named method with its line span, whether it calls parent::, and its body normalised
// (comments and whitespace removed) so two copies of a method compare by content, not by layout.
// Also the constants and properties the class declares: an override that adds no method can still
// add a constant or a property that a module reads by name.
// Uses PHP's own tokenizer: a regex brace counter is fooled by braces inside strings and comments.
// Usage: php php-methods.php <file.php>
if ($argc < 2 || !is_file($argv[1])) { fwrite(STDERR, "usage: php php-methods.php <file>\n"); exit(1); }
function next_token($t, $i) {                      // id (or text) of the next token, spaces and comments left out
    for ($i++; $i < count($t); $i++) {
        if (!is_array($t[$i])) return $t[$i];
        if (!in_array($t[$i][0], [T_COMMENT, T_DOC_COMMENT, T_WHITESPACE], true)) return $t[$i][0];
    }
    return null;
}
$t = token_get_all(file_get_contents($argv[1])); $n = count($t);
$res = ['class' => null, 'extends' => null, 'methods' => new stdClass(), 'constants' => [], 'properties' => []];
$level = 0; $paren = 0;  // outside method bodies, which are skipped whole below
for ($i = 0; $i < $n; $i++) {
    $tok = $t[$i];
    $txt = is_array($tok) ? $tok[1] : $tok;
    if ($txt === '{' || (is_array($tok) && $tok[0] === T_DOLLAR_OPEN_CURLY_BRACES)) $level++;
    if ($txt === '}') $level--;
    if ($txt === '(') $paren++;
    if ($txt === ')') $paren--;
    if ($level === 1 && is_array($tok) && $tok[0] === T_CONST) {      // const A = 1, B = 2;
        for ($j = $i + 1; $j < $n && $t[$j] !== ';'; $j++) {
            if (!is_array($t[$j]) || $t[$j][0] !== T_STRING) continue;
            $k = $j + 1; while ($k < $n && is_array($t[$k]) && $t[$k][0] === T_WHITESPACE) $k++;
            if ($t[$k] === '=') $res['constants'][] = $t[$j][1];
        }
        $i = $j; continue;
    }
    if ($level === 1 && $paren === 0 && is_array($tok) && $tok[0] === T_VARIABLE) {  // a property
        $res['properties'][] = substr($tok[1], 1);
        for ($j = $i + 1; $j < $n && $t[$j] !== ';'; $j++);              // skip its default value
        $i = $j; continue;
    }
    if (is_array($tok) && $tok[0] === T_CLASS && !$res['class']) {
        for ($j = $i + 1; $j < $n; $j++) { if (is_array($t[$j]) && $t[$j][0] === T_STRING) { $res['class'] = $t[$j][1]; break; } }
        for ($k = $j + 1; $k < $n && $t[$k] !== '{'; $k++) {
            if (is_array($t[$k]) && $t[$k][0] === T_EXTENDS) {
                for ($m = $k + 1; $m < $n; $m++) { if (is_array($t[$m]) && $t[$m][0] === T_STRING) { $res['extends'] = $t[$m][1]; break; } }
            }
        }
    }
    if (!(is_array($tok) && $tok[0] === T_FUNCTION)) continue;
    $j = $i + 1;
    while ($j < $n && is_array($t[$j]) && $t[$j][0] === T_WHITESPACE) $j++;
    if ($t[$j] === '&') { $j++; while ($j < $n && is_array($t[$j]) && $t[$j][0] === T_WHITESPACE) $j++; }
    if (!is_array($t[$j]) || $t[$j][0] !== T_STRING) continue;        // closure
    $name = $t[$j][1]; $start = $t[$j][2];
    $k = $j; while ($k < $n && $t[$k] !== '{' && $t[$k] !== ';') $k++;
    if ($t[$k] === ';') continue;                                      // abstract / interface
    // parent_always: a parent:: call in a statement of the body's top level that is not a branch
    // (if, else, a loop, switch, catch). A parent:: met only inside a branch leaves the other paths
    // to the override's own code. So does a `return` met before that call, when neither it nor the
    // blocks it sits in called parent:: first. The return of a closure does not leave the method.
    // A `}` ends a statement only when it closes a block: not inside parentheses (a condition), nor
    // when it closes an expression ("{$x}" in a string, a closure, a match, an anonymous class).
    // Not seen: a ternary or a short-circuit inside one statement; the `if (...): ... endif;` form; and a branch without braces that
    // calls parent:: and goes on is taken as covering the returns that follow it.
    $depth = 0; $body = ''; $parent = false; $always = false; $end = $start;
    $pdepth = 0; $atStart = false; $branch = false;
    $early = false; $called = [];                 // $called: open blocks that called parent::, by depth
    $ret = 0; $retParent = false;                 // depth of the return being read, 0 if none
    $closure = 0; $closureNext = false;           // depth of the closure being read, 0 if none
    $prev = null;                                 // previous token, spaces and comments left out
    $exprNext = []; $expr = [];                   // braces of an expression: awaited, by parenthesis depth; open, by depth
    $branchTokens = [T_IF, T_ELSE, T_ELSEIF, T_FOREACH, T_FOR, T_WHILE, T_DO, T_SWITCH, T_CATCH];
    $exprTokens = [T_FUNCTION, T_CLASS]; if (defined('T_MATCH')) $exprTokens[] = T_MATCH;
    $memberTokens = [T_OBJECT_OPERATOR, T_DOUBLE_COLON];
    if (defined('T_NULLSAFE_OBJECT_OPERATOR')) $memberTokens[] = T_NULLSAFE_OBJECT_OPERATOR;
    for ($m = $k; $m < $n; $m++) {
        $x = $t[$m]; $s = is_array($x) ? $x[1] : $x;
        if (is_array($x)) {
            $end = $x[2] + substr_count($x[1], "\n");
            if (in_array($x[0], [T_COMMENT, T_DOC_COMMENT, T_WHITESPACE], true)) continue;
        }
        if ($depth === 1 && $atStart) { $branch = is_array($x) && in_array($x[0], $branchTokens, true); $atStart = false; }
        if (is_array($x)) {
            // "{$x}" in a string is T_CURLY_OPEN whose text is "{" (counted below); "${x}" is not.
            if ($x[0] === T_DOLLAR_OPEN_CURLY_BRACES) { $depth++; $expr[$depth] = true; }
            if ($x[0] === T_STRING && strtolower($x[1]) === 'parent' && !in_array($prev, $memberTokens, true)
                    && next_token($t, $m) === T_DOUBLE_COLON) {
                $parent = true;
                if (!$branch && !$early) $always = true;
                if ($ret) $retParent = true; else $called[$depth] = true;
            }
            if ($x[0] === T_FUNCTION && !$closure) $closureNext = true;
            if (in_array($x[0], $exprTokens, true) && $prev !== T_DOUBLE_COLON) $exprNext[$pdepth] = true;
            if ($x[0] === T_RETURN && !$closure) { $ret = $depth; $retParent = false; }
        }
        if ($s === '(') $pdepth++;
        if ($s === ')') $pdepth--;
        if ($s === '{') {
            $depth++; if ($depth === 1) $atStart = true;
            if (is_array($x) || isset($exprNext[$pdepth])) $expr[$depth] = true;
            if (!is_array($x)) unset($exprNext[$pdepth]);
            if ($closureNext) { $closure = $depth; $closureNext = false; }
        }
        if ($s === '}') {
            unset($called[$depth]);
            if ($depth === $closure) $closure = 0;
            $block = !isset($expr[$depth]); unset($expr[$depth]);
            $depth--; if ($depth === 1 && $pdepth === 0 && $block) $atStart = true;
        }
        if ($s === ';' && $ret === $depth) { if (!$retParent && !$called) $early = true; $ret = 0; }
        if ($s === ';' && $depth === 1 && $pdepth === 0) $atStart = true;
        $body .= $s; $prev = is_array($x) ? $x[0] : $x;
        if ($depth === 0) { $i = $m; break; }
    }
    $res['methods']->$name = ['start' => $start, 'end' => $end, 'parent' => $parent,
                              'parent_always' => $always, 'norm' => $body];
}
echo json_encode($res);
