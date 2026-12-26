# Conformidade

Base: https://developers.tiktok.com/docs/en/content-sharing-guidelines (lida em 26/12/2026).

## Risco de não aprovação

As diretrizes listam como inaceitáveis aplicativos de teste ou de uso interno/privado e utilitários que enviam conteúdo para contas do próprio dono ou da equipe. Este sistema administra uma única conta, então **a auditoria pode ser negada**. Nada aqui tenta contornar isso. Sem aprovação, use o modo manual.

Cliente sem auditoria: até 5 usuários em 24 h, contas privadas e visibilidade `SELF_ONLY`.

## Regras implementadas

| Exigência | Onde |
|---|---|
| Dados do criador atualizados na tela e antes do envio | formulário e worker |
| Privacidade com as opções da API, sem pré-seleção | formulário e servidor |
| Comentários, Duet e Stitch desmarcados; bloqueados se a conta os desativa | idem |
| Divulgação comercial desligada por padrão; exige uma opção | idem |
| Conteúdo de marca não pode ser privado | idem |
| Declaração de uso de música e de conteúdo de marca | formulário |
| Prévia e consentimento explícito antes de qualquer envio | formulário; o worker recusa sem `consent_at` |
| Duração máxima da conta | formulário e worker |
| Sem marcas d'água ou alterações no vídeo | o arquivo original é enviado |
| Rascunho não é publicação | estados e restrição no banco |

Não há automação de navegador, login por senha nem API não oficial. Você responde pelos direitos do conteúdo enviado.
