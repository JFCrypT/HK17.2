import json
import itertools
import sympy as sp

def mat_mul(X, Y, q, n):
    return [[sum(X[i][k] * Y[k][j] for k in range(n)) % q for j in range(n)] for i in range(n)]

def mat_det_mod(M, q, n):
    # Calcula el determinante de una matriz mod q usando sympy
    M_sp = sp.Matrix(M)
    return int(M_sp.det()) % q

def attack(pub):
    q = pub["q"]
    n = len(pub["A"])
    A, B, TA, TB = pub["A"], pub["B"], pub["TA"], pub["TB"]
    
    # 1. Construir las potencias de A
    I = [[1 if i == j else 0 for j in range(n)] for i in range(n)]
    powers_A = [I]
    for _ in range(n - 1):
        powers_A.append(mat_mul(powers_A[-1], A, q, n))
        
    print(f"[*] Construyendo matriz del sistema X*B - TA*Y = 0 en Z_{q}...")
    sys_rows = []
    for i in range(n):
        for j in range(n):
            row = []
            for k in range(n):
                row.append(sum(powers_A[k][i][l] * B[l][j] for l in range(n)) % q)
            for k in range(n):
                row.append((-sum(TA[i][l] * powers_A[k][l][j] for l in range(n))) % q)
            sys_rows.append(row)
            
    # 2. Resolver el sistema en mod 2 (GF(2))
    print("[*] Resolviendo sistema en GF(2)...")
    sys_rows_mod2 = [[x % 2 for x in row] for row in sys_rows]
    n_eqs = len(sys_rows_mod2)
    n_vars = 2 * n
    
    A_mat = [row[:] for row in sys_rows_mod2]
    pivot_cols = []
    r = 0
    for c in range(n_vars):
        piv = next((i for i in range(r, n_eqs) if A_mat[i][c] != 0), None)
        if piv is None: continue
        A_mat[r], A_mat[piv] = A_mat[piv], A_mat[r]
        for i in range(n_eqs):
            if i != r and A_mat[i][c] != 0:
                A_mat[i] = [(a - b) % 2 for a, b in zip(A_mat[i], A_mat[r])]
        pivot_cols.append(c)
        r += 1
        
    free_vars = [c for c in range(n_vars) if c not in pivot_cols]
    print(f"[*] Dimensión del núcleo en GF(2): {len(free_vars)}")
    
    if not free_vars:
        print("[-] Núcleo trivial. No hay ataque posible.")
        return

    # 3. Probar combinaciones de variables libres para encontrar una Y invertible
    print("[*] Buscando una solución que genere una Y invertible en Z_16...")
    
    # Generar soluciones base para cada variable libre
    base_solutions = []
    for fv in free_vars:
        sol = [0] * n_vars
        sol[fv] = 1
        for i, c in enumerate(pivot_cols):
            sol[c] = (-A_mat[i][fv]) % 2
        base_solutions.append(sol)
        
    # Probar todas las combinaciones lineales (2^3 - 1 = 7 combinaciones)
    found_solution = False
    for coeffs in itertools.product([0, 1], repeat=len(free_vars)):
        if all(c == 0 for c in coeffs):
            continue
            
        # Combinar las soluciones base en mod 2
        sol2 = [0] * n_vars
        for c_idx, fv_idx in zip(coeffs, range(len(free_vars))):
            if c_idx:
                sol2 = [(a + b) % 2 for a, b in zip(sol2, base_solutions[fv_idx])]
                
        # Levantar de mod 2 a mod 16 (Hensel Lifting)
        current_sol = sol2[:]
        valid = True
        
        for k in range(1, 4): # mod 4, mod 8, mod 16
            mod_current = 1 << k
            mod_next = 1 << (k + 1)
            
            # Calcular error
            error = [sum(sys_rows[i][j] * current_sol[j] for j in range(n_vars)) % mod_next for i in range(n_eqs)]
            
            if any(e % mod_current != 0 for e in error):
                valid = False
                break
                
            error_divided = [e // mod_current for e in error]
            
            # Resolver M * delta = -error_divided mod 2
            M_aug = [[sys_rows_mod2[i][j] for j in range(n_vars)] + [(-error_divided[i]) % 2] for i in range(n_eqs)]
            
            delta = [0] * n_vars
            r_aug = 0
            pivot_cols_aug = []
            for c in range(n_vars):
                piv = next((i for i in range(r_aug, n_eqs) if M_aug[i][c] != 0), None)
                if piv is None: continue
                M_aug[r_aug], M_aug[piv] = M_aug[piv], M_aug[r_aug]
                for i in range(n_eqs):
                    if i != r_aug and M_aug[i][c] != 0:
                        M_aug[i] = [(a - b) % 2 for a, b in zip(M_aug[i], M_aug[r_aug])]
                pivot_cols_aug.append(c)
                r_aug += 1
                
            if any(M_aug[i][n_vars] != 0 for i in range(r_aug, n_eqs)):
                valid = False
                break
                
            for i, c in enumerate(pivot_cols_aug):
                delta[c] = M_aug[i][n_vars]
                
            current_sol = [(current_sol[i] + mod_current * delta[i]) % mod_next for i in range(n_vars)]
            
        if valid:
            # Extraer Y y verificar si es invertible mod 16
            y_coeffs = current_sol[n:]
            Y = [[0]*n for _ in range(n)]
            for k in range(n):
                for i in range(n):
                    for j in range(n):
                        Y[i][j] = (Y[i][j] + y_coeffs[k] * powers_A[k][i][j]) % q
                        
            det_Y = mat_det_mod(Y, q, n)
            if det_Y % 2 != 0: # Es invertible en Z_16
                print(f"[+] ¡Solución encontrada! det(Y) = {det_Y} (impar).")
                found_solution = True
                
                x_coeffs = current_sol[:n]
                X = [[0]*n for _ in range(n)]
                for k in range(n):
                    for i in range(n):
                        for j in range(n):
                            X[i][j] = (X[i][j] + x_coeffs[k] * powers_A[k][i][j]) % q
                            
                # Calcular M = X * TB * Y^-1
                Y_sp = sp.Matrix(Y)
                Y_inv_sp = Y_sp.inv_mod(q)
                if Y_inv_sp is None:
                    print("[-] Error calculando inversa.")
                    continue
                Y_inv = [[int(Y_inv_sp[i, j]) % q for j in range(n)] for i in range(n)]
                
                X_TB = mat_mul(X, TB, q, n)
                M = mat_mul(X_TB, Y_inv, q, n)
                
                print(f"[+] Matriz M recuperada. Coincide con la original: {M == pub['M']}")
                
                # Derivar oB
                def derive_oB(M, p):
                    n_dim = len(M)
                    b = n_dim // 4
                    S = [[sum(M[b*i + r][b*j + c] for r in range(b) for c in range(b)) for j in range(4)] for i in range(4)]
                    traversals = [
                        [(i, j) for i in range(4) for j in range(4)],
                        [(i, j) for i in range(4) for j in reversed(range(4))],
                        [(i, j) for j in range(4) for i in range(4)],
                        [(i, j) for j in range(4) for i in reversed(range(4))]
                    ]
                    for t in traversals:
                        seq = [S[i][j] for i, j in t]
                        o = tuple(int(str(seq[2*k]) + str(seq[2*k + 1])) % p for k in range(8))
                        if sum(x * x for x in o) % p != 0:
                            return o
                    return None
                    
                oB = derive_oB(M, pub["p"])
                print(f"[+] oB recuperado: {oB}")
                print(f"    Coincide con el original: {list(oB) == pub['oB']}")
                break
                
    if not found_solution:
        print("[-] No se encontró ninguna solución con Y invertible.")
        
if __name__ == "__main__":
    with open("publicos.json", "r") as f:
        pub = json.load(f)
    attack(pub)