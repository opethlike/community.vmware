# SPDX-License-Identifier: GPL-3.0-or-later

from unittest.mock import Mock, patch

import pytest

from ansible_collections.community.vmware.plugins.modules.vmware_portgroup import PyVmomi, VMwareHostPortGroup


@pytest.mark.parametrize("adapters,expected_order", [
    ({}, None),
    ({"active_adapters": [], "standby_adapters": []}, None),
    ({"active_adapters": ["vmnic1", "vmnic0"]}, (["vmnic1", "vmnic0"], [])),
    ({"standby_adapters": ["vmnic1"]}, ([], ["vmnic1"])),
    ({"active_adapters": ["vmnic0"], "standby_adapters": ["vmnic1"]}, (["vmnic0"], ["vmnic1"])),
])
def test_create_portgroup_failover_order(adapters, expected_order):
    host = Mock()
    module = Mock(check_mode=False)
    module.params = dict(hosts=["host"], cluster_name=None, portgroup="test", switch="vSwitch0", vlan_id=100,
                         security=None, traffic_shaping=None, state="present", teaming=dict(failback=True, **adapters))

    def connect(portgroup, module):
        portgroup.params = module.params
        portgroup.module = module

    with patch.object(PyVmomi, "__init__", connect), patch.object(PyVmomi, "get_all_host_objs", return_value=[host]):
        portgroup = VMwareHostPortGroup(module)
    portgroup.switch_object = Mock()
    portgroup.switch_object.spec.bridge.nicDevice = ["vmnic0", "vmnic1"]

    portgroup.create_host_port_group(host)

    spec = host.configManager.networkSystem.AddPortGroup.call_args.kwargs["portgrp"]
    policy = spec.policy.nicTeaming
    assert policy.rollingOrder is False
    if expected_order is None:
        assert policy.nicOrder is None
    else:
        assert (policy.nicOrder.activeNic, policy.nicOrder.standbyNic) == expected_order
