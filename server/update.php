<?php
// Coverage map updater. Run once a day by cron on the web host:
//   php /home/<user>/coverage-updater/update.php
// Looks at the newest release of the GitHub repository. If it is newer than what is installed,
// downloads the changed files, checks every size and sha256, backs up what they replace and
// swaps them in. Nothing is ever deleted: replaced files go to coverage-backups.
// Prints only when something changed or went wrong, so cron mail stays quiet.
// Options: --check (show what would happen, change nothing)

const REPO = 'atgabelotto/coverage-map';
const SITE_URL = 'https://coverage.689505.com';
define('HOME', dirname(__DIR__));
define('SITE', HOME . '/coverage.689505.com');
define('BACKUPS', HOME . '/coverage-backups');
const ALLOWED = '~^(index\.html|sw\.js|og\.png|data/meta\.json|data/cities\.json|data/coverage\.[0-9a-f]{10}\.pmtiles)$~';
const ORDER = ['pmtiles', 'data/cities.json', 'og.png', 'sw.js', 'data/meta.json', 'index.html'];

function note($m) {
    $line = date('Y-m-d H:i:s ') . $m . "\n";
    file_put_contents(__DIR__ . '/update.log', $line, FILE_APPEND);
    echo $line;
}
function stop($m) { note('STOPPED: ' . $m); exit(1); }

function fetch($url, $to = null, $range = null) {
    for ($try = 1; $try <= 3; $try++) {
        $c = curl_init($url);
        curl_setopt_array($c, [CURLOPT_FOLLOWLOCATION => true, CURLOPT_MAXREDIRS => 5, CURLOPT_CONNECTTIMEOUT => 30,
            CURLOPT_TIMEOUT => 900, CURLOPT_USERAGENT => 'coverage-map-updater/1.0', CURLOPT_SSL_VERIFYPEER => true,
            CURLOPT_SSL_VERIFYHOST => 2, CURLOPT_PROTOCOLS => CURLPROTO_HTTPS, CURLOPT_REDIR_PROTOCOLS => CURLPROTO_HTTPS]);
        if ($range) curl_setopt($c, CURLOPT_RANGE, $range);
        $f = $to ? fopen($to, 'wb') : null;
        curl_setopt($c, $f ? CURLOPT_FILE : CURLOPT_RETURNTRANSFER, $f ?: true);
        $body = curl_exec($c);
        $code = curl_getinfo($c, CURLINFO_HTTP_CODE);
        $err = curl_error($c);
        curl_close($c);
        if ($f) fclose($f);
        if ($body !== false && ($code == 200 || ($range && $code == 206))) return [$code, $body];
        if ($code == 404) break;
        sleep(10 * $try);
    }
    return [$code, false, $err];
}

$check = in_array('--check', $argv ?? []);
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }
if (!is_dir(SITE . '/data')) stop('site folder not found: ' . SITE);
$lock = fopen(__DIR__ . '/lock', 'c');
if (!flock($lock, LOCK_EX | LOCK_NB)) exit;   // an earlier run is still going

$have = json_decode(@file_get_contents(__DIR__ . '/installed.json') ?: '{}', true) ?: [];
$r = fetch('https://github.com/' . REPO . '/releases/latest/download/manifest.json');
if ($r[1] === false) stop("no manifest from GitHub (HTTP {$r[0]})");
$m = json_decode($r[1], true);
if (!preg_match('/^v\d{8}-\d{4}$/', $m['version'] ?? '')) stop('manifest not understood');
if ($m['version'] <= ($have['version'] ?? '')) { if ($check) note('up to date: ' . $m['version']); exit; }

// 1. the file list must be exactly what the site needs
$files = [];
foreach ($m['files'] as $f) {
    if (!preg_match(ALLOWED, $f['path']) || basename($f['path']) !== $f['asset'] || !preg_match('/^[0-9a-f]{64}$/', $f['sha256']))
        stop('unexpected file in manifest: ' . substr($f['path'], 0, 80));
    $files[substr($f['path'], -7) === 'pmtiles' ? 'pmtiles' : $f['path']] = $f;
}
if (array_diff(ORDER, array_keys($files)) || count($files) !== count(ORDER)) stop('manifest is incomplete');

// 2. download what changed, next to this script, and verify it
$new = [];
$in = __DIR__ . '/incoming';
if (!is_dir($in)) mkdir($in, 0700);
foreach (ORDER as $k) {
    $f = $files[$k];
    $live = SITE . '/' . $f['path'];
    if (is_file($live) && hash_file('sha256', $live) === $f['sha256']) continue;
    if ($check) { note("would update {$f['path']} ({$f['size']} bytes)"); continue; }
    $tmp = "$in/{$f['asset']}";
    $r = fetch('https://github.com/' . REPO . "/releases/download/{$m['version']}/{$f['asset']}", $tmp);
    if ($r[1] === false) stop("download failed: {$f['asset']} (HTTP {$r[0]})");
    if (filesize($tmp) !== $f['size'] || hash_file('sha256', $tmp) !== $f['sha256']) stop("checksum wrong: {$f['asset']}");
    $new[$k] = $f;
}
if ($check) exit;
$metaFile = isset($new['data/meta.json']) ? "$in/meta.json" : SITE . '/data/meta.json';
$meta = json_decode(file_get_contents($metaFile), true);
if (($meta['tiles'] ?? '') !== $files['pmtiles']['asset'] || count($meta['countries'] ?? []) < 150) stop('meta.json does not fit the map file');

// 3. back up what will be replaced, then swap in (each rename is atomic; the map file goes first)
$bak = BACKUPS . '/auto-before-' . $m['version'];
$undo = [];
foreach ($new as $k => $f) {
    $live = SITE . '/' . $f['path'];
    if (is_file($live)) {
        if (!is_dir(dirname("$bak/{$f['path']}"))) mkdir(dirname("$bak/{$f['path']}"), 0755, true);
        if (!copy($live, "$bak/{$f['path']}")) stop('could not back up ' . $f['path']);
        $undo[$f['path']] = "$bak/{$f['path']}";
    }
}
foreach ($new as $k => $f) {
    chmod("$in/{$f['asset']}", 0644);
    if (!rename("$in/{$f['asset']}", SITE . '/' . $f['path'])) { restore($undo); stop('could not install ' . $f['path'] . '; old version restored'); }
}
function restore($undo) { foreach ($undo as $p => $b) copy($b, SITE . "/$p"); }

// 4. look at the site from outside; go back if it is not right
$a = fetch(SITE_URL . '/data/meta.json?v=' . time());
$b = fetch(SITE_URL . '/data/' . $files['pmtiles']['asset'], null, '0-6');
if ($a[1] === false || hash('sha256', $a[1]) !== $files['data/meta.json']['sha256'] || $b[0] !== 206 || $b[1] !== 'PMTiles') {
    restore($undo);
    stop('the site did not answer correctly after the update; old version restored');
}

// 5. keep the previous map file for pages still open; set older ones aside
$prev = $have['tiles'] ?? null;
foreach (glob(SITE . '/data/coverage.*.pmtiles') as $p) {
    $n = basename($p);
    if ($n !== $files['pmtiles']['asset'] && $prev !== null && $n !== $prev) rename($p, BACKUPS . "/$n");
}
file_put_contents(__DIR__ . '/installed.json', json_encode(['version' => $m['version'], 'tiles' => $files['pmtiles']['asset'], 'installed' => date('c')]));
note("updated to {$m['version']}: " . implode(', ', array_column($new, 'path')));
