"""Translate downloader failures without inferring a video's access policy."""

import re


def _matches(text, patterns):
    return any(re.search(pattern, text) for pattern in patterns)


def friendly_error(detail):
    """Return an actionable Portuguese message while retaining unknown reasons.

    yt-dlp suggests cookies for unrelated failures, including bot checks on
    public videos. Classify explicit reasons before generic authentication and
    never use the mere mention of cookies as evidence of restricted content.
    """
    raw = str(detail).strip()
    # A warning about a missing runtime must not hide the actual fatal error.
    errors = re.findall(r"^\s*ERROR:\s*(.+)$", raw, flags=re.MULTILINE | re.IGNORECASE)
    cleaned = errors[-1].strip() if errors else raw
    lower = cleaned.lower().replace("\u2019", "'").replace("\u2018", "'")
    all_messages = raw.lower().replace("\u2019", "'").replace("\u2018", "'")

    bot_check = _matches(lower, (
        r"confirm (?:that )?you(?:'re| are) not a bot",
        r"verify (?:that )?you(?:'re| are) (?:not a bot|human)",
        r"(?:bot|anti-bot|antibot) (?:detection|verification|check|protection)",
        r"\bcaptcha\b",
        r"(?:ip|network|traffic).{0,45}(?:blocked|blocklisted|suspicious)",
        r"unusual traffic",
    ))
    authentication_required = _matches(lower, (
        r"(?:login|log in|sign in|authentication) (?:is )?required",
        r"requires? (?:a |an )?(?:login|authentication)",
        r"(?:you (?:must|need to)|please) (?:log in|login|sign in)",
        r"\bsign in to (?:view|watch|access|continue)\b",
        r"only (?:available|accessible) (?:for|to) (?:registered|logged[- ]in) users",
    ))

    if re.search(r"could not copy (?:[\w -]+ )?cookie database", lower):
        return (
            "Não foi possível copiar a sessão do navegador. Feche completamente o navegador escolhido, "
            "inclusive em segundo plano, e tente novamente. Se persistir, confira a permissão de leitura do perfil."
        )

    if "failed to decrypt with dpapi" in lower:
        return (
            "O sistema impediu a leitura da sessão desse navegador. Selecione um arquivo cookies.txt "
            "exportado por você de uma sessão autorizada do navegador."
        )

    # yt-dlp emits this diagnostic as a WARNING, followed by a bot/login ERROR.
    # It explains that final failure, but must not conceal an unrelated error.
    expired_session = re.search(
        r"provided (?:youtube )?account cookies are no longer valid", all_messages
    )
    if expired_session and (bot_check or authentication_required):
        return (
            "A sessão do YouTube fornecida expirou ou deixou de ser válida. Entre novamente no YouTube "
            "no navegador escolhido e tente outra vez. Se usa um arquivo de cookies, selecione uma cópia atualizada."
        )

    if bot_check:
        return (
            "O site pediu uma verificação contra robôs para esta conexão. "
            "Isso também pode ocorrer com vídeos públicos. Selecione sua sessão de navegador "
            "ou um arquivo de cookies válido e tente novamente."
        )

    if _matches(lower, (
        r"\bprivate (?:video|content)\b",
        r"\b(?:video|content) (?:is|has been made) private\b",
    )):
        return "Este conteúdo é privado. Selecione uma sessão de uma conta autorizada pelo proprietário a acessá-lo."

    if _matches(lower, (
        r"\bage[- ]restrict",
        r"(?:confirm|verify) your age",
        r"(?:inappropriate|unsuitable) for some (?:users|viewers)",
        r"(?:minimum|required) age",
    )):
        return "Este conteúdo exige verificação de idade. Confirme a idade no site e selecione a sessão dessa conta."

    if _matches(lower, (
        r"\bmembers?[- ]only\b",
        r"\bsubscribers?[- ]only\b",
        r"available (?:only )?to (?:channel )?(?:members|subscribers)",
        r"join this channel",
        r"(?:requires?|require) (?:a |an )?(?:payment|subscription|purchase)",
    )):
        return "Este conteúdo é exclusivo para membros, assinantes ou compradores. Selecione a sessão de uma conta com esse acesso."

    if re.search(r"\bdrm\b", lower):
        return "Este conteúdo usa DRM e não é compatível com o AquaLink."

    if _matches(lower, (
        r"\b(?:http (?:error )?)?429\b",
        r"too many requests",
        r"\brate[- ]limit",
    )):
        return "O site limitou as solicitações desta conexão. Aguarde alguns minutos e tente novamente."

    if _matches(lower, (
        r"no supported javascript runtime",
        r"javascript runtime.{0,60}(?:not found|unavailable|missing|not installed)",
        r"(?:signature|nsig|n|javascript) challenge.{0,60}(?:failed|failure|could not)",
        r"challenge solving failed",
        r"(?:signature|nsig) (?:extraction|solving) failed",
        r"unable to extract (?:initial )?(?:signature|nsig)",
    )):
        return (
            "O motor não conseguiu processar a verificação JavaScript do site. "
            "Clique em Atualizar motor e tente de novo."
        )

    if re.search(r"http error (?:404|410)\b", lower):
        return "Página não encontrada. Confira o link."

    if "unsupported url" in lower:
        return "Este site não é reconhecido. Tente Atualizar motor."

    if authentication_required:
        return (
            "O site exige autenticação para este acesso. Selecione sua sessão de navegador "
            "ou um arquivo de cookies de uma conta autorizada."
        )

    if _matches(lower, (
        r"timed? out",
        r"\btimeout\b",
        r"connection (?:reset|refused|aborted|closed)",
        r"(?:failed|unable) to (?:establish|open) (?:a )?(?:new )?connection",
        r"name or service not known",
        r"name resolution",
        r"getaddrinfo failed",
        r"network is unreachable",
        r"temporary failure in (?:name resolution|connection)",
    )):
        return f"Falha de conexão. Verifique a internet e tente novamente. Detalhe: {cleaned[:260]}"

    if _matches(lower, (
        r"\bvideo (?:is )?unavailable\b",
        r"\b(?:video|content) (?:is )?not available\b",
        r"\b(?:video|content) has been (?:removed|deleted)\b",
        r"not available in your (?:country|region)",
        r"uploader has not made this video available",
    )):
        return f"O vídeo está indisponível para este acesso. Motivo informado: {cleaned[:260]}"

    return f"Falha: {cleaned[:260]}" if cleaned else "O download falhou sem informar um motivo."
