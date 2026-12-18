#!/usr/bin/env python3
"""
hk172_attack.py - Ataque pasivo a HK17.2 (Castro Tramontina, Kamlofsky, Hecht - I CyberAr 2026).

El atacante usa SOLO valores publicos: A, B, q, u, v, T_A, T_B, p, o_A, r_A, r_B.

  1. Resuelve el sistema lineal  X*B = T_A*Y  con X, Y en span{I, A, ..., A^(N-1)}  (mod q).
  2. Recupera la matriz compartida  M = X * T_B * Y^-1.
  3. Deriva o_B de M con los recorridos publicos del articulo.
  4. Calcula la clave  k = (r_A * o_B^-1) * r_B   (misma formula que usa Bob, ec. 39).

Modos de uso
  Demostracion (genera una ejecucion honesta del protocolo y la ataca):
      python3 hk172_attack.py --q 1000003 --p 1000033 --seed 1
      python3 hk172_attack.py --q 1000003 --p 1000033 --seed 1 --dump publicos.json

  Ataque sobre una ejecucion real (valores publicos en JSON):
      python3 hk172_attack.py --json publicos.json --out resultado.json

Formato del JSON de entrada (enteros; matrices como listas de filas; octoniones como listas de 8):
  {"q":..., "p":..., "u":..., "v":..., "A":[[...]], "B":[[...]], "TA":[[...]], "TB":[[...]],
   "oA":[8], "rA":[8], "rB":[8],
   "M":[[...]], "oB":[8], "k":[8]}      <- estos tres son OPCIONALES: si estan, se usan solo para verificar.

Notas
  * q y p deben ser primos (el algebra lineal y los inversos se hacen modulo primo).
  * Los octoniones se construyen por Cayley-Dickson. Si la implementacion de referencia usa otra tabla
    (plano de Fano), M y o_B recuperados siguen siendo correctos (no dependen de la tabla), pero la clave k
    debe recalcularse con la multiplicacion propia:  k = (r_A * inv(o_B)) * r_B.
  * Solo requiere Python 3.8+ y numpy.
"""
import argparse, json, random, sys, time
import numpy as np


# ---------------------------------------------------------------- aritmetica matricial mod q
class Mat:
    def __init__(self, q, n):
        self.q, self.n = q, n

    def arr(self, rows):
        return np.array([[int(x) % self.q for x in r] for r in rows], dtype=object)

    def rand(self, rng):
        return self.arr([[rng.randrange(self.q) for _ in range(self.n)] for _ in range(self.n)])

    def eye(self):
        return np.identity(self.n, dtype=object)

    def mul(self, X, Y):
        return X.dot(Y) % self.q

    def pow(self, X, e):
        R, P = self.eye(), X.copy()
        while e:
            if e & 1:
                R = self.mul(R, P)
            P = self.mul(P, P)
            e >>= 1
        return R

    def poly(self, coeffs, A):
        R, P = np.zeros((self.n, self.n), dtype=object), self.eye()
        for c in coeffs:
            R = (R + c * P) % self.q
            P = self.mul(P, A)
        return R

    def inv(self, X):
        q, n = self.q, self.n
        M = [list(map(int, X[i])) + [int(i == j) for j in range(n)] for i in range(n)]
        for c in range(n):
            piv = next((r for r in range(c, n) if M[r][c] % q), None)
            if piv is None:
                return None
            M[c], M[piv] = M[piv], M[c]
            iv = pow(M[c][c], -1, q)
            M[c] = [x * iv % q for x in M[c]]
            for r in range(n):
                if r != c and M[r][c]:
                    f = M[r][c]
                    M[r] = [(a - f * b) % q for a, b in zip(M[r], M[c])]
        return np.array([row[n:] for row in M], dtype=object)


def nullspace_random_vector(rows, ncols, q, rng):
    """Vector aleatorio no nulo del nucleo (mod q primo) y dimension del nucleo."""
    M = [list(r) for r in rows]
    piv_cols, r = [], 0
    for c in range(ncols):
        piv = next((i for i in range(r, len(M)) if M[i][c] % q), None)
        if piv is None:
            continue
        M[r], M[piv] = M[piv], M[r]
        iv = pow(M[r][c], -1, q)
        M[r] = [x * iv % q for x in M[r]]
        for i in range(len(M)):
            if i != r and M[i][c]:
                f = M[i][c]
                M[i] = [(a - f * b) % q for a, b in zip(M[i], M[r])]
        piv_cols.append(c)
        r += 1
        if r == len(M):
            break
    free = [c for c in range(ncols) if c not in piv_cols]
    x = [0] * ncols
    for c in free:
        x[c] = rng.randrange(1, q)
    for i, c in enumerate(piv_cols):
        x[c] = (-sum(M[i][f] * x[f] for f in free)) % q
    return x, len(free)


# ---------------------------------------------------------------- octoniones mod p (Cayley-Dickson)
class Oct:
    def __init__(self, p):
        self.p = p

    def _qm(self, a, b):
        p = self.p
        a0, a1, a2, a3 = a
        b0, b1, b2, b3 = b
        return ((a0*b0 - a1*b1 - a2*b2 - a3*b3) % p, (a0*b1 + a1*b0 + a2*b3 - a3*b2) % p,
                (a0*b2 - a1*b3 + a2*b0 + a3*b1) % p, (a0*b3 + a1*b2 - a2*b1 + a3*b0) % p)

    def _qc(self, a):
        return (a[0], -a[1] % self.p, -a[2] % self.p, -a[3] % self.p)

    def _qa(self, a, b):
        return tuple((x + y) % self.p for x, y in zip(a, b))

    def _qs(self, a, b):
        return tuple((x - y) % self.p for x, y in zip(a, b))

    def mul(self, x, y):  # (a,b)(c,d) = (ac - d*b, da + bc*)
        a, b, c, d = x[:4], x[4:], y[:4], y[4:]
        return self._qs(self._qm(a, c), self._qm(self._qc(d), b)) + \
               self._qa(self._qm(d, a), self._qm(b, self._qc(c)))

    def add(self, x, y):
        return tuple((s + t) % self.p for s, t in zip(x, y))

    def neg(self, x):
        return tuple(-s % self.p for s in x)

    def scal(self, c, x):
        return tuple(c * s % self.p for s in x)

    def norm(self, x):
        return sum(s * s for s in x) % self.p

    def inv(self, x):
        ni = pow(self.norm(x), -1, self.p)
        return ((x[0] * ni) % self.p,) + tuple((-s * ni) % self.p for s in x[1:])

    def pow_left(self, x, e):  # ((x*x)*x)...*x
        R = x
        for _ in range(e - 1):
            R = self.mul(R, x)
        return R

    def poly(self, coeffs, x):
        R, P = (0,) * 8, (1, 0, 0, 0, 0, 0, 0, 0)
        for c in coeffs:
            R = self.add(R, self.scal(c, P))
            P = self.mul(P, x)
        return R

    def rand(self, rng):
        return tuple(rng.randrange(self.p) for _ in range(8))


# ---------------------------------------------------------------- derivacion publica de o_B (sec. 4.3)
def derive_oB(M, p):
    n = M.shape[0]
    b = n // 4  # 8 para N = 32
    S = [[int(sum(int(M[b*i + r][b*j + c]) for r in range(b) for c in range(b))) for j in range(4)]
         for i in range(4)]
    traversals = [
        [(i, j) for i in range(4) for j in range(4)],            # R1: izq->der, arriba->abajo
        [(i, j) for i in range(4) for j in reversed(range(4))],  # R2: der->izq, arriba->abajo
        [(i, j) for j in range(4) for i in range(4)],            # R3: arriba->abajo, izq->der
        [(i, j) for j in range(4) for i in reversed(range(4))],  # R4: abajo->arriba, izq->der
    ]
    for t in traversals:
        seq = [S[i][j] for i, j in t]
        o = tuple(int(str(seq[2*k]) + str(seq[2*k + 1])) % p for k in range(8))
        if sum(x * x for x in o) % p != 0:
            return o
    raise ValueError("ningun candidato invertible")


# ---------------------------------------------------------------- el ataque
def attack(pub, rng):
    q, p, u, v = pub["q"], pub["p"], pub["u"], pub["v"]
    n = len(pub["A"])
    mt, oc = Mat(q, n), Oct(p)
    A, B, TA, TB = (mt.arr(pub[k]) for k in ("A", "B", "TA", "TB"))
    rA, rB = tuple(pub["rA"]), tuple(pub["rB"])

    # Paso 1: X*B - T_A*Y = 0, con X = sum x_i A^i, Y = sum y_i A^i  -> N^2 ecuaciones, 2N incognitas
    powers = [mt.eye()]
    for _ in range(n - 1):
        powers.append(mt.mul(powers[-1], A))
    cols = [mt.mul(P, B).flatten() for P in powers] + [((-mt.mul(TA, P)) % q).flatten() for P in powers]
    rows = [[int(cols[c][e]) for c in range(2 * n)] for e in range(n * n)]

    # Paso 2: cualquier solucion con Y invertible da M = X * T_B * Y^-1
    for _ in range(20):
        sol, dim = nullspace_random_vector(rows, 2 * n, q, rng)
        X, Y = mt.poly(sol[:n], A), mt.poly(sol[n:], A)
        Yi = mt.inv(Y)
        if Yi is not None:
            break
    else:
        raise RuntimeError("no se encontro Y invertible")
    M = mt.mul(mt.mul(X, TB), Yi)

    # Pasos 3 y 4
    oB = derive_oB(M, p)
    k = oc.mul(oc.mul(rA, oc.inv(oB)), rB)
    return M, oB, k, dim


# ---------------------------------------------------------------- ejecucion honesta (modo demostracion)
def honest_run(q, p, rng, n=32, deg_oct=5):
    mt, oc = Mat(q, n), Oct(p)
    A, B = mt.rand(rng), mt.rand(rng)
    u, v = rng.randrange(2, 257), rng.randrange(2, 257)
    G = mt.poly([rng.randrange(q) for _ in range(n)], A)
    J = mt.poly([rng.randrange(q) for _ in range(n)], A)
    TA = mt.mul(mt.mul(mt.pow(G, u), B), mt.pow(G, v))
    TB = mt.mul(mt.mul(mt.pow(J, u), B), mt.pow(J, v))
    MA = mt.mul(mt.mul(mt.pow(G, u), TB), mt.pow(G, v))
    MB = mt.mul(mt.mul(mt.pow(J, u), TA), mt.pow(J, v))
    assert (MA == MB).all(), "M_A != M_B"
    oB = derive_oB(MA, p)

    oA, oS1, oS2 = oc.rand(rng), oc.rand(rng), oc.rand(rng)
    m, nn = rng.randrange(2, 257), rng.randrange(2, 257)
    f = [rng.randrange(p) for _ in range(deg_oct + 1)]
    h = [rng.randrange(p) for _ in range(deg_oct + 1)]
    PA = oc.mul(oc.pow_left(oc.poly(f, oA), m), oc.pow_left(oc.poly(f, oc.add(oc.neg(oA), oS1)), m))
    PB = oc.mul(oc.pow_left(oc.poly(h, oA), nn), oc.pow_left(oc.poly(h, oc.add(oc.neg(oA), oS2)), nn))
    rA, rB = oc.mul(PA, oB), oc.mul(PB, oB)
    kA = oc.mul(PA, rB)
    kB = oc.mul(oc.mul(rA, oc.inv(oB)), rB)
    assert kA == kB, "k_A != k_B"
    tolist = lambda X: [[int(x) for x in r] for r in X]
    return {"q": q, "p": p, "u": u, "v": v, "A": tolist(A), "B": tolist(B), "TA": tolist(TA), "TB": tolist(TB),
            "oA": list(oA), "rA": list(rA), "rB": list(rB),
            "M": tolist(MA), "oB": list(oB), "k": list(kA)}


def main():
    ap = argparse.ArgumentParser(description="Ataque pasivo a HK17.2")
    ap.add_argument("--json", help="archivo JSON con los valores publicos de una ejecucion real")
    ap.add_argument("--out", help="archivo JSON donde guardar M, o_B y k recuperados")
    ap.add_argument("--q", type=int, default=1000003, help="modulo matricial (primo) para la demostracion")
    ap.add_argument("--p", type=int, default=1000033, help="modulo de octoniones (primo) para la demostracion")
    ap.add_argument("--seed", type=int, default=1, help="semilla de la demostracion")
    ap.add_argument("--dump", help="guardar los valores de la demostracion en este JSON (formato de --json)")
    a = ap.parse_args()
    rng = random.Random(a.seed)

    if a.json:
        with open(a.json) as fh:
            pub = json.load(fh)
        print(f"Atacando la ejecucion en {a.json}")
    else:
        t0 = time.time()
        pub = honest_run(a.q, a.p, rng)
        print(f"Demostracion: q={a.q}  p={a.p}  u={pub['u']}  v={pub['v']}  "
              f"(protocolo honesto: {time.time() - t0:.1f} s)")
        if a.dump:
            with open(a.dump, "w") as fh:
                json.dump(pub, fh)
            print(f"Valores guardados en {a.dump}")

    t1 = time.time()
    M, oB, k, dim = attack({kk: pub[kk] for kk in ("q", "p", "u", "v", "A", "B", "TA", "TB", "oA", "rA", "rB")}, rng)
    print(f"Ataque: {time.time() - t1:.1f} s   (dimension del nucleo: {dim})")
    print(f"o_B recuperado = {list(oB)}")
    print(f"k   recuperada = {list(k)}")
    if "M" in pub:
        print(f"  M   coincide: {[[int(x) for x in r] for r in M] == pub['M']}")
    if "oB" in pub:
        print(f"  o_B coincide: {list(oB) == list(pub['oB'])}")
    if "k" in pub:
        print(f"  k   coincide: {list(k) == list(pub['k'])}")
    if a.out:
        with open(a.out, "w") as fh:
            json.dump({"M": [[int(x) for x in r] for r in M], "oB": list(oB), "k": list(k)}, fh)
        print(f"Resultado guardado en {a.out}")


if __name__ == "__main__":
    main()
