"""Incorpora al directorio de empresas los resultados del artefacto "Llamadas G215".

El artefacto guarda una llamada por empresa en su base (colección `llamadas`,
doc id = id de la empresa en su `empresas.json`). Python no puede leer esa base
directo: el orquestador (H0) la baja con las herramientas de artefactos y le
pasa los archivos a este script.

  1. db_list slug=4d124e45-b9db-4e15-8469-a19cba3cb3f4 collection=llamadas
     limit=1000 as_file=true  -> copiar a <TRABAJO>/llamadas/llamadas-raw.txt
  2. read_file slug=4d124e45-... paths=["empresas.json"]
     -> copiar a <TRABAJO>/llamadas/empresas-llamadas.json

Uso:
  python3 -I importar_llamadas.py --llamadas llamadas-raw.txt \
      --empresas empresas-llamadas.json \
      [--directorio /mnt/project-files/claude/empresas-contacto-g215.csv] \
      [--informe <carpeta de la corrida>/llamadas-importadas.json] [--fecha AAAA-MM-DD] [--simular]

Qué hace con cada llamada:
  - mail_nuevo válido: pasa a ser el email principal de la empresa (lo dio la empresa por
    teléfono, es el dato más confiable); el anterior queda en emails_extra. Si el anterior
    había rebotado, el estado vuelve a "Sin contactar". Los socios ("Socio – no contactar")
    no se tocan: el mail va a emails_extra. Deja fuente_contacto
    "llamada telefónica G215 (dd/mm/aaaa)", medio_sugerido "Mail" y fecha_busqueda = fecha
    de la llamada, así H8 no la vuelve a buscar.
  - estado "dc" (Descartar empresa): estado_contacto "Descartada – no contactar" (sale de
    las colas como los socios) y fecha_busqueda, para que H8 no la busque. No se aplica a
    socios ni a empresas que ya respondieron (queda un aviso).
  - Empresa que no está en el directorio y tiene mail: se agrega como fila nueva.
  - El resto de los estados (no atendió, número inexistente, otro) no cambia nada.

Es idempotente: correrlo dos veces con los mismos datos no cambia nada la segunda vez.
"""
import argparse, csv, io, json, os, re, sys, unicodedata, datetime

DIR_DEF = '/mnt/project-files/claude/empresas-contacto-g215.csv'
NO_TOCAR = ('Socio', 'Descartada')
REBOTE = ('Rebotó', 'Error – no entregado')
DESCARTADA = 'Descartada – no contactar'
SUFIJOS = re.compile(r'(sociedadanonima|sacifia|sacifi|saicf|sacif|saic|saci|sic|sas|srl|sa|ute|ltda|sca|scs)$')
RE_MAIL = re.compile(r'^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$')


def plano(s):
    s = unicodedata.normalize('NFKD', str(s or '').lower())
    return ''.join(c for c in s if not unicodedata.combining(c))


def nn(s):
    return re.sub(r'[^a-z0-9]', '', plano(s))


def nn_corto(s):
    n = nn(s)
    return SUFIJOS.sub('', n) or n


def cuit_ok(c):
    c = re.sub(r'\D', '', str(c or ''))
    return c if len(c) == 11 and c[:2] in ('30', '33', '34') else ''


def limpiar_mail(m):
    """Devuelve (mail, aviso). Quita tildes de la parte local (p. ej. administración@)."""
    m0 = (m or '').strip().strip('<>').strip()
    m = plano(m0).replace(' ', '')
    if not RE_MAIL.match(m):
        return '', f'mail inválido: {m0!r}'
    return m, (f'mail corregido: {m0!r} -> {m!r}' if m != m0.lower() else '')


def mails_de(r):
    txt = ' '.join([r.get('email') or '', r.get('emails_extra') or ''])
    return {x.lower() for x in re.findall(r'[^\s|/;,]+@[^\s|/;,]+', txt)}


def fecha_llamada(d, por_defecto):
    ts = d.get('ts')
    if isinstance(ts, (int, float)) and ts > 0:
        tz = datetime.timezone(datetime.timedelta(hours=-3))
        return datetime.datetime.fromtimestamp(ts / 1000, tz).strftime('%Y-%m-%d')
    m = re.match(r'(\d{1,2})/(\d{1,2})/(\d{4})', str(d.get('when') or ''))
    if m:
        return f'{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}'
    return por_defecto


def leer_llamadas(path):
    """Lee la salida de db_list (una línea JSON por doc, con o sin aviso adelante)."""
    out = {}
    for l in open(path, encoding='utf-8'):
        l = l.strip()
        if not l or '{' not in l:
            continue
        try:
            d = json.loads(l[l.find('{'):])
        except Exception:
            continue
        if isinstance(d, dict) and d.get('id') and isinstance(d.get('data'), dict):
            out[d['id']] = d['data']
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--llamadas', required=True)
    ap.add_argument('--empresas', required=True)
    ap.add_argument('--directorio', default=DIR_DEF)
    ap.add_argument('--informe')
    ap.add_argument('--fecha', default=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).strftime('%Y-%m-%d'))
    ap.add_argument('--simular', action='store_true', help='no escribe el directorio')
    a = ap.parse_args()

    llam = leer_llamadas(a.llamadas)
    emp = {e['id']: e for e in json.load(open(a.empresas, encoding='utf-8'))}
    raw = open(a.directorio, encoding='utf-8-sig').read()
    rd = csv.DictReader(io.StringIO(raw), delimiter=';')
    cols = rd.fieldnames
    rows = list(rd)

    por_cuit, por_nom, por_corto = {}, {}, {}
    for r in rows:
        c = cuit_ok(r.get('cuit'))
        if c:
            por_cuit.setdefault(c, r)
        nombres = [r.get('empresa')] + re.split(r'\s*\|\s*|\s*;\s*', r.get('otros_nombres') or '')
        for n in nombres:
            if nn(n):
                por_nom.setdefault(nn(n), r)
                por_corto.setdefault(nn_corto(n), r)

    def buscar(e):
        for c in e.get('cuit') or []:
            if cuit_ok(c) in por_cuit:
                return por_cuit[cuit_ok(c)]
        n = e.get('name') or ''
        return por_nom.get(nn(n)) or por_corto.get(nn_corto(n))

    inf = {'fecha': a.fecha, 'llamadas': len(llam), 'mail_principal': [], 'mail_reemplaza_rebote': [],
           'mail_reemplaza': [], 'mail_extra': [], 'ya_estaba': [], 'descartadas': [], 'nuevas_filas': [], 'avisos': [], 'sin_empresa': []}
    cambios = 0
    for lid, d in sorted(llam.items()):
        e = emp.get(lid)
        estado = d.get('estado') or ''
        mail, aviso = limpiar_mail(d.get('mail_nuevo')) if d.get('mail_nuevo') else ('', '')
        if aviso:
            inf['avisos'].append(f'{lid}: {aviso}')
        if not e:
            if mail or estado == 'dc':
                inf['sin_empresa'].append(lid)
            continue
        if not mail and estado != 'dc':
            continue
        f = fecha_llamada(d, a.fecha)
        fdmy = f'{f[8:10]}/{f[5:7]}/{f[:4]}'
        r = buscar(e)
        nombre = e.get('name')
        if r is None:
            if not mail:
                inf['avisos'].append(f'{lid}: descartada pero no está en el directorio ({nombre})')
                continue
            r = {k: '' for k in cols}
            r['empresa'] = nombre
            r['cuit'] = next((cuit_ok(c) for c in e.get('cuit') or [] if cuit_ok(c)), '')
            r['telefono'] = ' / '.join(e.get('tels') or [])
            r['web'] = (e.get('web') or [''])[0]
            r['estado_contacto'] = 'Sin contactar'
            rows.append(r)
            por_nom[nn(nombre)] = r
            inf['nuevas_filas'].append(nombre)
        antes = dict(r)
        estado_dir = r.get('estado_contacto') or ''
        protegida = estado_dir.startswith(NO_TOCAR)

        if mail:
            fuente = f'llamada telefónica G215 ({fdmy})'
            actual = (r.get('email') or '').strip()
            ex = [x for x in re.split(r'\s*\|\s*', r.get('emails_extra') or '') if x and x.lower() != mail]
            if actual.lower() == mail:
                inf['ya_estaba'].append(f'{r["empresa"]}: {mail}')
                if estado_dir in REBOTE:
                    inf['avisos'].append(f'{r["empresa"]}: el mail de la llamada ({mail}) es el que figura como rebotado')
            elif protegida:
                if mail not in mails_de(r):
                    r['emails_extra'] = ' | '.join(ex + [mail])
                    inf['mail_extra'].append(f'{r["empresa"]}: {mail}')
                else:
                    inf['ya_estaba'].append(f'{r["empresa"]}: {mail}')
            else:
                r['email'] = mail
                if actual and actual.lower() not in mails_de({'email': ' '.join(ex)}):
                    ex.append(actual)
                r['emails_extra'] = ' | '.join(ex)
                if not actual:
                    inf['mail_principal'].append(f'{r["empresa"]}: {mail}')
                elif estado_dir in REBOTE:
                    r['estado_contacto'] = 'Sin contactar'
                    inf['mail_reemplaza_rebote'].append(f'{r["empresa"]}: {actual} -> {mail}')
                else:
                    inf['mail_reemplaza'].append(f'{r["empresa"]}: {actual} -> {mail} (el anterior queda en emails_extra)')
            fc = r.get('fuente_contacto') or ''
            if 'llamada telefónica G215' not in fc:
                r['fuente_contacto'] = (fc + ' | ' if fc else '') + fuente
            if not r.get('estado_contacto') or r['estado_contacto'] == 'Sin medio de contacto':
                r['estado_contacto'] = 'Sin contactar'
            if not protegida and r.get('estado_contacto') != DESCARTADA:
                r['medio_sugerido'] = 'Mail'
            if (r.get('fecha_busqueda') or '') < f:
                r['fecha_busqueda'] = f

        if estado == 'dc' and estado_dir == DESCARTADA:
            pass
        elif estado == 'dc' and not protegida and estado_dir != 'Respondió':
            if r.get('estado_contacto') != DESCARTADA:
                r['estado_contacto'] = DESCARTADA
                r['medio_sugerido'] = DESCARTADA
                inf['descartadas'].append(r['empresa'])
            if (r.get('fecha_busqueda') or '') < f:
                r['fecha_busqueda'] = f
        elif estado == 'dc':
            inf['avisos'].append(f'{r["empresa"]}: marcada "Descartar" en Llamadas pero su estado es "{estado_dir}"; no se cambió')

        if r != antes:
            cambios += 1

    inf['filas_cambiadas'] = cambios
    if cambios and not a.simular:
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=cols, delimiter=';', extrasaction='ignore',
                           lineterminator='\r\n' if '\r\n' in raw else '\n')
        w.writeheader()
        w.writerows(rows)
        tmp = a.directorio + '.tmp'
        with open(tmp, 'w', encoding='utf-8-sig', newline='') as fh:
            fh.write(out.getvalue())
        os.replace(tmp, a.directorio)
    if a.informe:
        os.makedirs(os.path.dirname(os.path.abspath(a.informe)), exist_ok=True)
        json.dump(inf, open(a.informe, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps({k: (v if isinstance(v, int) or isinstance(v, str) else len(v)) for k, v in inf.items()}, ensure_ascii=False))
    for x in inf['avisos']:
        print('AVISO', x)


if __name__ == '__main__':
    sys.exit(main())
