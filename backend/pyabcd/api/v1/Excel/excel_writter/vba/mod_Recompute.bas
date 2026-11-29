Attribute VB_Name = "mod_Recompute"
Option Explicit

' ============================================================================
' Moteur de recalcul hors ligne pour l'export "valeurs (VBA)" — formules OBFUSQUÉES.
' ============================================================================
' Principe :
'   - Au repos, les cellules de sortie sont VIDES : aucune formule dans la grille.
'   - Les formules réelles sont stockées CHIFFRÉES (RC4 + base64) dans la feuille
'     très masquée REGISTRY_SHEET, écrite par l'exporter (Excel_writter_vba.py).
'   - Recompute() : déchiffre chaque formule, l'injecte, laisse Excel calculer
'     L'ENSEMBLE en une passe (résolution des dépendances par Excel), puis fige
'     tout en valeurs.
'
' Contrat du registre (REGISTRY_SHEET), en-tête ligne 1, une ligne par colonne :
'   A = feuille cible            (ex. "sheet_hidden")
'   B = lettre de colonne        (ex. "C")
'   C = formule CHIFFRÉE (base64 du RC4 de la formule UTF-8, SANS le "=" initial)
'
' OBF_KEY doit être IDENTIQUE à la clé côté serveur (EXCEL_VBA_OBF_KEY /
' DEFAULT_OBF_KEY de Excel_writter_vba.py), sinon le déchiffrement donne du
' charabia. ASCII uniquement. Ce n'est PAS de la confidentialité (la clé est ici,
' dans le fichier) : c'est de l'obfuscation — ça arrête le dézippage-lecture.
' ============================================================================

Public Const REGISTRY_SHEET As String = "sheet_vba_formulas"
Public Const INPUTS_SHEET As String = "sheet_Inputs"

' À CHANGER pour votre projet, et à répercuter côté serveur.
Private Const OBF_KEY As String = "pyabcd-vba-obfuscation-key-change-me"

Private Const B64_MAP As String = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


Public Sub Recompute()
    Dim wsReg As Worksheet, wsIn As Worksheet
    Dim prevCalc As XlCalculation
    Dim restoreState As Boolean

    On Error GoTo fail

    Set wsReg = ThisWorkbook.Worksheets(REGISTRY_SHEET)
    Set wsIn = ThisWorkbook.Worksheets(INPUTS_SHEET)

    Dim lastDataRow As Long
    lastDataRow = wsIn.Cells(wsIn.Rows.Count, 1).End(xlUp).Row
    If lastDataRow < 2 Then Exit Sub   ' aucun bâtiment

    Dim lastReg As Long
    lastReg = wsReg.Cells(wsReg.Rows.Count, 1).End(xlUp).Row
    If lastReg < 2 Then Exit Sub       ' registre vide

    Dim n As Long
    n = lastReg - 1
    Dim data() As Variant
    data = wsReg.Range("A2:C" & lastReg).Value   ' tableau n x 3

    Dim keyBytes() As Byte
    keyBytes = StrConv(OBF_KEY, vbFromUnicode)

    prevCalc = Application.Calculation
    restoreState = True
    Application.Calculation = xlCalculationManual
    Application.ScreenUpdating = False
    Application.EnableEvents = False

    Dim ranges() As Range
    ReDim ranges(1 To n)
    Dim count As Long
    count = 0

    Dim i As Long
    ' --- Passe 1 : déchiffrer et injecter toutes les formules ---
    For i = 1 To n
        Dim shName As String, colL As String, encF As String, baseF As String
        shName = Trim$(CStr(data(i, 1)))
        colL = Trim$(CStr(data(i, 2)))
        encF = Trim$(CStr(data(i, 3)))

        If Len(shName) > 0 And Len(colL) > 0 And Len(encF) > 0 Then
            baseF = DecryptFormula(encF, keyBytes)
            If Len(baseF) > 0 Then
                If Left$(baseF, 1) <> "=" Then baseF = "=" & baseF

                Dim ws As Worksheet
                Set ws = ThisWorkbook.Worksheets(shName)

                Dim rng As Range
                Set rng = ws.Range(colL & "2:" & colL & lastDataRow)
                rng.ClearContents
                ws.Range(colL & "2").Formula = baseF
                If lastDataRow > 2 Then
                    ws.Range(colL & "2").AutoFill Destination:=rng, Type:=xlFillDefault
                End If

                count = count + 1
                Set ranges(count) = rng
            End If
        End If
    Next i

    ' --- Calcul global : Excel résout toutes les dépendances en une fois ---
    Application.Calculate

    ' --- Passe 2 : figer chaque colonne en valeurs ---
    For i = 1 To count
        ranges(i).Value = ranges(i).Value
    Next i

    Application.Calculation = prevCalc
    Application.EnableEvents = True
    Application.ScreenUpdating = True
    MsgBox "Recalcul terminé (" & count & " colonne(s), " & (lastDataRow - 1) & _
           " bâtiment(s)).", vbInformation
    Exit Sub

fail:
    If restoreState Then Application.Calculation = prevCalc
    Application.EnableEvents = True
    Application.ScreenUpdating = True
    MsgBox "Échec du recalcul : " & Err.Description, vbExclamation
End Sub


' ---------------------------------------------------------------------------
' Déchiffrement : base64 -> RC4 -> UTF-8. Tout en VBA pur (aucun appel d'API
' Win32 ni CreateObject : ne déclenche pas les règles ASR/antivirus).
' ---------------------------------------------------------------------------

Private Function DecryptFormula(ByVal b64 As String, keyBytes() As Byte) As String
    DecryptFormula = Utf8ToString(Rc4(keyBytes, Base64Decode(b64)))
End Function

Private Function Base64Decode(ByVal s As String) As Byte()
    Static p2(0 To 15) As Long
    Dim t As Long
    If p2(0) = 0 Then
        p2(0) = 1
        For t = 1 To 15: p2(t) = p2(t - 1) * 2: Next t
    End If

    Dim clean As String, ch As String, i As Long
    For i = 1 To Len(s)
        ch = Mid$(s, i, 1)
        If ch = "=" Then Exit For
        If InStr(B64_MAP, ch) > 0 Then clean = clean & ch
    Next i

    Dim outLen As Long
    outLen = (Len(clean) * 6) \ 8
    Dim out() As Byte
    If outLen <= 0 Then
        ReDim out(0 To 0)
        Base64Decode = out
        Exit Function
    End If
    ReDim out(0 To outLen - 1)

    Dim buffer As Long, bits As Long, oi As Long, val As Long
    buffer = 0: bits = 0: oi = 0
    For i = 1 To Len(clean)
        val = InStr(B64_MAP, Mid$(clean, i, 1)) - 1
        buffer = buffer * 64 + val
        bits = bits + 6
        If bits >= 8 Then
            bits = bits - 8
            out(oi) = (buffer \ p2(bits)) And 255
            buffer = buffer And (p2(bits) - 1)
            oi = oi + 1
        End If
    Next i
    Base64Decode = out
End Function

Private Function Rc4(keyBytes() As Byte, data() As Byte) As Byte()
    Dim s(0 To 255) As Long
    Dim i As Long, j As Long, tmp As Long
    Dim kLo As Long, kLen As Long
    kLo = LBound(keyBytes)
    kLen = UBound(keyBytes) - kLo + 1

    For i = 0 To 255: s(i) = i: Next i
    j = 0
    For i = 0 To 255
        j = (j + s(i) + keyBytes(kLo + (i Mod kLen))) And 255
        tmp = s(i): s(i) = s(j): s(j) = tmp
    Next i

    Dim dLo As Long, n As Long
    dLo = LBound(data)
    n = UBound(data) - dLo + 1
    Dim out() As Byte
    If n <= 0 Then
        ReDim out(0 To 0)
        Rc4 = out
        Exit Function
    End If
    ReDim out(0 To n - 1)

    i = 0: j = 0
    Dim k As Long
    For k = 0 To n - 1
        i = (i + 1) And 255
        j = (j + s(i)) And 255
        tmp = s(i): s(i) = s(j): s(j) = tmp
        out(k) = data(dLo + k) Xor CByte(s((s(i) + s(j)) And 255))
    Next k
    Rc4 = out
End Function

Private Function Utf8ToString(b() As Byte) As String
    Dim res As String, i As Long, n As Long, c As Long, cp As Long
    i = LBound(b)
    n = UBound(b)
    Do While i <= n
        c = b(i)
        If c < &H80 Then
            res = res & Chr$(c)
            i = i + 1
        ElseIf (c And &HE0) = &HC0 And i + 1 <= n Then
            cp = (c And &H1F) * &H40 + (b(i + 1) And &H3F)
            res = res & ChrW$(cp)
            i = i + 2
        ElseIf (c And &HF0) = &HE0 And i + 2 <= n Then
            cp = (c And &HF) * &H1000 + (b(i + 1) And &H3F) * &H40 + (b(i + 2) And &H3F)
            res = res & ChrW$(cp)
            i = i + 3
        Else
            ' Séquence 4 octets (hors périmètre des formules) ou tronquée : ignorée.
            i = i + 1
        End If
    Loop
    Utf8ToString = res
End Function


' ---------------------------------------------------------------------------
' Auto-test hors ligne du déchiffrement : lancer depuis l'éditeur VBA (F5)
' TANT QUE OBF_KEY vaut encore la valeur par défaut. Doit afficher exactement :
'     IF(sheet_Inputs!A2>0,1,0)
' Si ça affiche du charabia, le portage base64/RC4/UTF-8 est en cause (et non
' le reste du classeur). Vecteur généré côté Python (vba/obfuscation.py) avec la
' clé par défaut. Après avoir changé OBF_KEY, ce test n'est plus significatif.
' ---------------------------------------------------------------------------
Public Sub VbaSelfTest()
    Dim keyBytes() As Byte
    keyBytes = StrConv(OBF_KEY, vbFromUnicode)
    Dim got As String
    got = DecryptFormula("dtpgp0OrYPYLxuFgUUIxbtnEojPbyOw8uw==", keyBytes)
    MsgBox "Déchiffré : " & got & vbCrLf & vbCrLf & _
           "Attendu   : IF(sheet_Inputs!A2>0,1,0)", vbInformation
End Sub
