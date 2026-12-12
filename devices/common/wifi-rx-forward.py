#!/usr/bin/env python3
"""Initialize the Ethernet skb metadata before the SC2355 W2W TX handoff."""
from pathlib import Path

HELPER = '''static void rx_skb_forward(struct net_device *ndev, struct sk_buff *skb)
{
\t/* W2W bypasses sprd_netif_rx(), so initialize Ethernet metadata here.
\t * Restore the complete frame before entering the normal TX path.
\t */
\tskb->protocol = eth_type_trans(skb, ndev);
\tskb_reset_network_header(skb);
\tskb_push(skb, ETH_HLEN);
\tdev_queue_xmit(skb);
}

'''


def apply(kernel):
    path=Path(kernel)/'drivers/unisoc_platform/sprd_wlan_combo/sc2355/rx.c'
    text=path.read_text()
    old_uc='\t\tskb->dev = ndev;\n\t\tdev_queue_xmit(skb);'
    old_bc='\t\t\t\t\ttx_skb->dev = ndev;\n\t\t\t\t\tdev_queue_xmit(tx_skb);'
    new_uc='\t\trx_skb_forward(ndev, skb);'
    new_bc='\t\t\t\t\trx_skb_forward(ndev, tx_skb);'
    declaration='static void rx_skb_process('
    if HELPER in text:
        if old_uc in text or old_bc in text or text.count(new_uc)!=1 or text.count(new_bc)!=1:
            raise ValueError('Incomplete SC2355 W2W metadata adaptation')
        return
    if 'static void rx_skb_forward(' in text or text.count(old_uc)!=1 or text.count(old_bc)!=1 or text.count(declaration)!=1:
        raise ValueError('Unexpected SC2355 W2W forwarding source')
    text=text.replace(declaration,HELPER+declaration,1)
    text=text.replace(old_uc,new_uc,1).replace(old_bc,new_bc,1)
    path.write_text(text)


if __name__=='__main__':
    import sys
    apply(sys.argv[1])
