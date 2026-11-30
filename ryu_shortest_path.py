#!/usr/bin/env python3
"""
Controlador SDN Ryu (OpenFlow 1.3) com descoberta LLDP, encaminhamento por
caminho mínimo (Dijkstra / NetworkX) e árvore geradora lógica exclusiva para
quadros de difusão (ARP/broadcast), evitando loops na topologia em anel.

Execução:
    ryu-manager --observe-links ryu_shortest_path.py
"""

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types
from ryu.topology import event
from ryu.topology.api import get_switch, get_link
import networkx as nx


class ShortestPathRingController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.net = nx.DiGraph()
        self.mst = nx.Graph()
        self.datapaths = {}
        self.mac_to_location = {}  # mac -> (dpid, port)
        self.inter_switch_ports = {}  # dpid -> set(port_no)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        self.datapaths[datapath.id] = datapath

        # Regra table-miss (prioridade 0): encaminha pacotes desconhecidos ao controlador
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)

    def add_flow(self, datapath, priority, match, actions, idle_timeout=0, hard_timeout=0):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            match=match,
            instructions=inst,
            idle_timeout=idle_timeout,
            hard_timeout=hard_timeout,
        )
        datapath.send_msg(mod)

    def _atualizar_topologia(self):
        """Reconstrói o grafo direcionado e a árvore geradora lógica para broadcast."""
        switches = get_switch(self, None)
        links = get_link(self, None)

        self.net.clear()
        self.inter_switch_ports.clear()
        undirected = nx.Graph()

        for sw in switches:
            dpid = sw.dp.id
            self.net.add_node(dpid)
            undirected.add_node(dpid)
            self.inter_switch_ports[dpid] = set()

        for lk in links:
            src_dpid, src_port = lk.src.dpid, lk.src.port_no
            dst_dpid, dst_port = lk.dst.dpid, lk.dst.port_no
            self.net.add_edge(src_dpid, dst_dpid, port=src_port)
            undirected.add_edge(src_dpid, dst_dpid)
            self.inter_switch_ports.setdefault(src_dpid, set()).add(src_port)
            self.inter_switch_ports.setdefault(dst_dpid, set()).add(dst_port)

        if undirected.number_of_nodes() > 0:
            self.mst = nx.minimum_spanning_tree(undirected)

    @set_ev_cls([event.EventSwitchEnter, event.EventLinkAdd, event.EventLinkDelete])
    def topology_change_handler(self, ev):
        self._atualizar_topologia()

    def _broadcast_sem_loop(self, datapath, msg, in_port):
        """Encaminha broadcast apenas nas portas de acesso (hosts) e arestas da MST."""
        dpid = datapath.id
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        actions = []

        portas_mst = set()
        if dpid in self.mst:
            for vizinho in self.mst.neighbors(dpid):
                if self.net.has_edge(dpid, vizinho):
                    portas_mst.add(self.net[dpid][vizinho]["port"])

        portas_inter_sw = self.inter_switch_ports.get(dpid, set())

        for port_no in datapath.ports:
            if port_no == in_port or port_no >= ofproto.OFPP_MAX:
                continue
            # Encaminha se for porta de host (não inter-switch) ou se pertencer à MST
            if (port_no not in portas_inter_sw) or (port_no in portas_mst):
                actions.append(parser.OFPActionOutput(port_no))

        if actions:
            data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
            out = parser.OFPPacketOut(
                datapath=datapath,
                buffer_id=msg.buffer_id,
                in_port=in_port,
                actions=actions,
                data=data,
            )
            datapath.send_msg(out)

    def _instalar_caminho_minimo(self, src_mac, dst_mac, path, dst_port):
        """Instala regras OpenFlow (prioridade 100) ao longo do caminho mínimo Dijkstra."""
        for idx, dpid in enumerate(path):
            dp = self.datapaths.get(dpid)
            if dp is None:
                continue
            parser = dp.ofproto_parser
            out_port = dst_port if idx == len(path) - 1 else self.net[dpid][path[idx + 1]]["port"]
            match = parser.OFPMatch(eth_src=src_mac, eth_dst=dst_mac)
            actions = [parser.OFPActionOutput(out_port)]
            self.add_flow(dp, priority=100, match=match, actions=actions)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        dpid = datapath.id
        in_port = msg.match["in_port"]

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None:
            return

        # Ignora quadros LLDP e IPv6 de descoberta
        if eth.ethertype in (ether_types.ETH_TYPE_LLDP, ether_types.ETH_TYPE_IPV6):
            return

        src, dst = eth.src, eth.dst

        # Registra localização do host apenas em portas de borda (não inter-switch)
        if in_port not in self.inter_switch_ports.get(dpid, set()):
            self.mac_to_location[src] = (dpid, in_port)

        # Broadcast/Multicast ou destino ainda desconhecido: usa MST lógica
        if dst == "ff:ff:ff:ff:ff:ff" or dst not in self.mac_to_location:
            self._broadcast_sem_loop(datapath, msg, in_port)
            return

        dst_dpid, dst_port = self.mac_to_location[dst]
        if dpid not in self.net or dst_dpid not in self.net:
            self._atualizar_topologia()
            self._broadcast_sem_loop(datapath, msg, in_port)
            return

        try:
            path = nx.shortest_path(self.net, source=dpid, target=dst_dpid)
        except nx.NetworkXNoPath:
            return

        self._instalar_caminho_minimo(src, dst, path, dst_port)

        # Encaminha o primeiro pacote imediatamente
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        out_port = dst_port if len(path) == 1 else self.net[dpid][path[1]]["port"]
        actions = [parser.OFPActionOutput(out_port)]
        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data,
        )
        datapath.send_msg(out)
