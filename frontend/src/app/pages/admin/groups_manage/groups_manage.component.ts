import { Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { Group } from '../../../components/groupEntities';
import { GroupService } from '../../../services/group_service';
import { Kind } from '../../../components/kindEntities';
import { KindService } from '../../../services/kind_service';
import { BackendRequestManager } from '../../../shared/backend-request-manager';
import { thermalStudiesNotice } from '../../../services/bat_service';
@Component({
    standalone: true,
    imports: [CommonModule, FormsModule],
    templateUrl: './groups_manage.component.html',
    styleUrls: ['./groups_manage.component.scss'],
})
export class GroupsManageComponent {
    groups: Group[] = [];
    maxConcurrentRequests: number = 30;
    asyncMode: boolean = false;
    kinds: Kind[] = [];

    constructor(private groupService: GroupService, private kindService: KindService, private backendRequestManager: BackendRequestManager) {}
    ngOnInit() {
        // Nettoie toutes les requêtes en attente au démarrage
        this.backendRequestManager.clean();
        // Initialise les valeurs depuis le BackendRequestManager
        this.maxConcurrentRequests = this.backendRequestManager.getMaxConcurrentRequests();
        this.asyncMode = this.backendRequestManager.getAsyncMode();
        this.groupService.getGroupList().subscribe((data) => {
            this.groups = data;
        });
        // Récupère la liste des kinds disponibles pour les calculs
        this.kindService.getKindList().subscribe((kinds) => {
            this.kinds = kinds || [];
        });
    }
    addGroup(){
        const value = window.prompt('Entrez le nom du groupe à créer :');
        if (!value) return;
        // id=0 : placeholder, non transmis par setGroup() — l'id réel est assigné côté serveur à la création
        const gr: Group = { id: 0, name: value, emails: '' };
        this.groupService.setGroup(gr).subscribe((data) => {
            this.ngOnInit();
        });;
    }
    saveGroup(group: Group){
        this.groupService.setGroup(group).subscribe((data) => {
            this.ngOnInit();
        });
    }
    removeGroup(index:number){
        var gr : Group = this.groups[index]
        this.groupService.removeGroup(gr).subscribe((data) => {
            const thermal = thermalStudiesNotice(data?.thermal_studies_deleted);
            if (thermal) {
                alert(thermal);
            }
            this.ngOnInit();
        });
    }
    savegroup_emails(index:number,event:FocusEvent){
        const emails = (event.target as HTMLInputElement).value;
        this.groups[index].emails = emails;
        this.saveGroup(this.groups[index]);
    }
    
    getEmails(group: Group): string[] {
        if (!group.emails) return [''];
        return group.emails.split(';');
    }

    updateEmail(group: Group, idx: number, event: Event) {
        const value = (event.target as HTMLInputElement).value;
        const emails = this.getEmails(group);
        emails[idx] = value;
        group.emails = emails.join(';');
        this.saveGroup(group);
    }

    addEmail(group: Group) {
        const emails = this.getEmails(group);
        emails.push('');
        group.emails = emails.join(';');
    }

    removeEmail(group: Group, idx: number) {
        const emails = this.getEmails(group);
        emails.splice(idx, 1);
        group.emails = emails.join(';');
        this.saveGroup(group);
    }

    // Gestion de group.calculation (stringified JSON représentant un array de kind_id)
    private parseCalculations(group: Group): number[] {
        if (!group.calculation) return [];
        try {
            const parsed = JSON.parse(group.calculation);
            if (Array.isArray(parsed)) return parsed.map((v: any) => Number(v)).filter((n: number) => !isNaN(n));
            return [];
        } catch (_) {
            return [];
        }
    }

    isKindChecked(group: Group, kindId: number): boolean {
        const arr = this.parseCalculations(group);
        return arr.indexOf(kindId) !== -1;
    }

    onCalculationToggle(group: Group, kindId: number, event: Event) {
        const checked = (event.target as HTMLInputElement).checked;
        const arr = this.parseCalculations(group);
        const idx = arr.indexOf(kindId);
        if (checked && idx === -1) {
            arr.push(kindId);
        } else if (!checked && idx !== -1) {
            arr.splice(idx, 1);
        }
        group.calculation = JSON.stringify(arr);
        this.saveGroup(group);
    }
    
    updateMaxConcurrentRequests(event: Event) {
        const value = (event.target as HTMLInputElement).value;
        const numValue = parseInt(value, 10);
        if (!isNaN(numValue) && numValue > 0) {
            this.maxConcurrentRequests = numValue;
            this.backendRequestManager.setMaxConcurrentRequests(numValue);
        }
    }

    updateAsyncMode(event: Event) {
        const enabled = (event.target as HTMLInputElement).checked;
        this.asyncMode = enabled;
        this.backendRequestManager.setAsyncMode(enabled);
    }
}
