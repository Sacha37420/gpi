def simplify(text,maj=False,num=False,other={}) :
    stext=""
    Min = "abcdefghijklmnopqrstuvwxyz"
    Maj = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    Num = {
        "0":"zero",
        "1":"un",
        "2":"deux",
        "3":"trois",
        "4":"quatre",
        "5":"cinq",
        "6":"six",
        "7":"sept",
        "8":"huit",
        "9":"neuf"
    }
    for x in text :
        if x in Min :
            stext+=x
        elif x in Maj :
            if maj :
                stext+=x
            else :
                stext+=Min[Maj.index(x)]
        elif x in Num :
            if num :
                stext+=x
            else :
                stext+=Num[x]
        elif x in other :
            stext+=other[x]
    return stext[:50]
