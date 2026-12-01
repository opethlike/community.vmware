# SPDX-License-Identifier: GPL-3.0-or-later

from unittest.mock import Mock

import pytest
from pyVmomi import vim

from ansible_collections.community.vmware.plugins.modules.vmware_portgroup import VMwareHostPortGroup
from ...utils import AnsibleFailJson, fail_json


@pytest.fixture
def manager():
    host = Mock()
    host.name = 'host'
    host.configManager.networkSystem.networkInfo.vswitch = [vim.host.VirtualSwitch(name='vSwitch0')]
    host.config.network.portgroup = [
        vim.host.PortGroup(spec=vim.host.PortGroup.Specification(name='VM Network', vswitchName='isolated_vSwitch'))
    ]
    manager = VMwareHostPortGroup.__new__(VMwareHostPortGroup)
    manager.module = Mock(check_mode=False)
    manager.module.fail_json.side_effect = fail_json
    manager.hosts = [host]
    manager.switch = 'vSwitch0'
    manager.portgroup = 'VM Network'
    return manager


@pytest.mark.parametrize('switch_name, expected_changed', [('vSwitch0', True), ('isolated_vSwitch', False)])
def test_remove_portgroup_only_on_requested_switch(manager, switch_name, expected_changed):
    manager.state = 'absent'
    host = manager.hosts[0]
    host.config.network.portgroup[0].spec.vswitchName = switch_name

    manager.process_state()

    assert manager.module.exit_json.call_args.kwargs['changed'] is expected_changed
    remove = host.configManager.networkSystem.RemovePortGroup
    if expected_changed:
        remove.assert_called_once_with(pgName='VM Network')
    else:
        remove.assert_not_called()


def test_present_conflicts_with_portgroup_on_another_switch(manager):
    manager.state = 'present'
    with pytest.raises(AnsibleFailJson, match="already exists on vSwitch 'isolated_vSwitch'"):
        manager.process_state()
    manager.hosts[0].configManager.networkSystem.AddPortGroup.assert_not_called()
