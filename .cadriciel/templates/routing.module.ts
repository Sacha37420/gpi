import { NgModule } from '@angular/core';
import { RouterModule } from '@angular/router';
{{#each imports}}
import { {{name}} } from '{{path}}';
{{/each}}

@NgModule({
  imports: [RouterModule.forChild([
    {{#each routes}}
    {
      path: '{{path}}',
      {{#if component}}
      component: {{component}},
      {{/if}}
      {{#if children}}
      children: [
        {{#each children}}
        {
          path: '{{path}}',
          component: {{component}},
        },
        {{/each}}
      ],
      {{/if}}
    },
    {{/each}}
  ])],
  exports: [RouterModule],
})
export class HomeRoutingModule {}